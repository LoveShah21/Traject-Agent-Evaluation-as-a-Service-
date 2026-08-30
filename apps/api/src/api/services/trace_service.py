import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4
from api.config import settings
from api.core.database import db_manager
from api.services.project_service import project_service
from traject_schemas.events import CanonicalEvent, SpanRecord
from traject_trajectory.normalizer import (
    parse_otlp_resource_spans,
    span_to_clickhouse_record,
    normalize_span_to_event
)
from traject_trajectory.reconstruction import reconstruct_trajectory, SessionTrajectory

logger = logging.getLogger("traject.services.trace")

# In-memory fallback caches for testing when DBs are offline
_MEM_TRACES: Dict[str, Dict[str, Any]] = {}
_MEM_SESSIONS: Dict[str, Dict[str, Any]] = {}
_MEM_SPANS: Dict[str, List[Dict[str, Any]]] = {}


class TraceService:
    async def ingest_otlp_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Ingests an OTLP trace payload, enqueues to Redis Stream, and processes spans."""
        flat_spans = parse_otlp_resource_spans(payload)
        if not flat_spans:
            return {
                "status": "EMPTY",
                "message": "No spans found in payload",
                "span_count": 0,
                "traces": []
            }

        trace_ids = list({s["trace_id"] for s in flat_spans if s.get("trace_id")})

        # 1. Enqueue to Redis Stream if available
        if db_manager.redis_client:
            try:
                await db_manager.redis_client.xadd(
                    settings.REDIS_STREAM_KEY,
                    {"payload": json.dumps(payload, default=str)},
                    maxlen=10000
                )
            except Exception as e:
                logger.warning(f"Failed to enqueue to Redis stream: {e}")

        # 2. Process and store spans into ClickHouse and PostgreSQL
        await self.process_and_store_spans(flat_spans)

        return {
            "status": "INGESTED",
            "span_count": len(flat_spans),
            "trace_ids": trace_ids,
            "ingested_at": datetime.now(timezone.utc).isoformat()
        }

    async def process_and_store_spans(self, flat_spans: List[Dict[str, Any]]) -> None:
        """Stores spans in ClickHouse and updates PostgreSQL traces and sessions."""
        if not flat_spans:
            return

        # Group spans by trace_id
        spans_by_trace: Dict[str, List[Dict[str, Any]]] = {}
        for s in flat_spans:
            tid = str(s.get("trace_id", ""))
            if tid:
                spans_by_trace.setdefault(tid, []).append(s)

        # 1. Insert Spans into ClickHouse
        clickhouse_records: List[SpanRecord] = []
        for span in flat_spans:
            rec = span_to_clickhouse_record(
                span,
                default_project_id=project_service.DEFAULT_PROJECT_ID,
                default_agent_version_id=project_service.DEFAULT_AGENT_VERSION_ID
            )
            clickhouse_records.append(rec)

        if db_manager.ch_client:
            try:
                rows_to_insert = [
                    [
                        r.timestamp, r.trace_id, r.span_id, r.parent_span_id,
                        r.project_id, r.agent_version_id, r.span_name, r.span_kind,
                        r.event_type, r.start_time, r.end_time, r.duration_ms,
                        r.model_provider, r.model_name, r.tool_name, r.tool_arguments,
                        r.tool_result, r.input_tokens, r.output_tokens, r.total_tokens,
                        r.estimated_cost, r.status, r.error_type, r.error_message,
                        r.attributes, r.events, r.resource_attributes
                    ]
                    for r in clickhouse_records
                ]
                column_names = [
                    "timestamp", "trace_id", "span_id", "parent_span_id",
                    "project_id", "agent_version_id", "span_name", "span_kind",
                    "event_type", "start_time", "end_time", "duration_ms",
                    "model_provider", "model_name", "tool_name", "tool_arguments",
                    "tool_result", "input_tokens", "output_tokens", "total_tokens",
                    "estimated_cost", "status", "error_type", "error_message",
                    "attributes", "events", "resource_attributes"
                ]
                db_manager.ch_client.insert("spans", rows_to_insert, column_names=column_names)
                logger.info(f"Inserted {len(rows_to_insert)} spans into ClickHouse")
            except Exception as e:
                logger.error(f"Error inserting spans into ClickHouse: {e}")

        # In-memory store fallback
        for span in flat_spans:
            tid = span["trace_id"]
            _MEM_SPANS.setdefault(tid, []).append(span)

        # 2. Process each trace in PostgreSQL
        for trace_id, trace_spans in spans_by_trace.items():
            trajectory = reconstruct_trajectory(trace_spans)
            
            # Extract metadata tags from root span or attributes
            first_span = trace_spans[0]
            attrs = first_span.get("attributes", {})
            res_attrs = first_span.get("resource_attributes", {})

            proj_id_raw = attrs.get("traject.project_id") or res_attrs.get("traject.project_id")
            agent_ver_raw = attrs.get("traject.agent_version_id") or res_attrs.get("traject.agent_version_id")
            session_id_raw = attrs.get("traject.session_id")

            try:
                project_id = UUID(str(proj_id_raw)) if proj_id_raw else project_service.DEFAULT_PROJECT_ID
            except Exception:
                project_id = project_service.DEFAULT_PROJECT_ID

            try:
                agent_version_id = UUID(str(agent_ver_raw)) if agent_ver_raw else project_service.DEFAULT_AGENT_VERSION_ID
            except Exception:
                agent_version_id = project_service.DEFAULT_AGENT_VERSION_ID

            try:
                session_id = UUID(str(session_id_raw)) if session_id_raw else uuid4()
            except Exception:
                session_id = uuid4()

            start_time = trajectory.start_time or datetime.now(timezone.utc)
            end_time = trajectory.end_time or start_time

            # PostgreSQL insertion / update
            if db_manager.pg_pool:
                try:
                    await project_service.ensure_defaults()
                    async with db_manager.pg_pool.acquire() as conn:
                        # 1. Insert into tracing.traces
                        trace_db_id = uuid4()
                        await conn.execute("""
                            INSERT INTO tracing.traces (
                                id, trace_id, project_id, agent_version_id, start_time, end_time,
                                status, span_count, is_complete
                            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                            ON CONFLICT (trace_id) DO UPDATE SET
                                start_time = EXCLUDED.start_time,
                                end_time = EXCLUDED.end_time,
                                status = 'NORMALIZED',
                                span_count = EXCLUDED.span_count,
                                is_complete = EXCLUDED.is_complete;
                        """, trace_db_id, trace_id, project_id, agent_version_id, start_time, end_time,
                        "NORMALIZED", len(trace_spans), trajectory.is_complete)

                        # 2. Insert into tracing.sessions
                        await conn.execute("""
                            INSERT INTO tracing.sessions (
                                id, project_id, trace_id, agent_version_id, trajectory_hash,
                                status, started_at, ended_at
                            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                            ON CONFLICT (id) DO UPDATE SET
                                trajectory_hash = EXCLUDED.trajectory_hash,
                                status = 'READY',
                                started_at = EXCLUDED.started_at,
                                ended_at = EXCLUDED.ended_at;
                        """, session_id, project_id, trace_id, agent_version_id, trajectory.trajectory_hash,
                        "READY", start_time, end_time)

                        # 3. Backfill tracing.traces.session_id
                        await conn.execute("""
                            UPDATE tracing.traces SET session_id = $1 WHERE trace_id = $2;
                        """, session_id, trace_id)
                except Exception as e:
                    logger.error(f"Error persisting trace/session to PostgreSQL: {e}")

            # Memory fallback record
            _MEM_TRACES[trace_id] = {
                "id": str(uuid4()),
                "trace_id": trace_id,
                "project_id": str(project_id),
                "agent_version_id": str(agent_version_id),
                "session_id": str(session_id),
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "status": "NORMALIZED",
                "span_count": len(trace_spans),
                "is_complete": trajectory.is_complete
            }
            _MEM_SESSIONS[str(session_id)] = {
                "id": str(session_id),
                "project_id": str(project_id),
                "trace_id": trace_id,
                "agent_version_id": str(agent_version_id),
                "trajectory_hash": trajectory.trajectory_hash,
                "status": "READY",
                "started_at": start_time.isoformat(),
                "ended_at": end_time.isoformat(),
                "trajectory": trajectory.model_dump(mode="json")
            }

    async def list_traces(
        self,
        project_id: Optional[UUID] = None,
        agent_version_id: Optional[UUID] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Lists traces matching filters."""
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    query = "SELECT * FROM tracing.traces WHERE 1=1"
                    args = []
                    idx = 1
                    if project_id:
                        query += f" AND project_id = ${idx}"
                        args.append(project_id)
                        idx += 1
                    if agent_version_id:
                        query += f" AND agent_version_id = ${idx}"
                        args.append(agent_version_id)
                        idx += 1
                    query += f" ORDER BY created_at DESC LIMIT ${idx} OFFSET ${idx+1};"
                    args.extend([limit, offset])
                    rows = await conn.fetch(query, *args)
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error querying traces: {e}")
        res = list(_MEM_TRACES.values())
        if project_id:
            res = [r for r in res if r.get("project_id") == str(project_id)]
        if agent_version_id:
            res = [r for r in res if r.get("agent_version_id") == str(agent_version_id)]
        return res[offset:offset+limit]

    async def get_trace(self, trace_id: str) -> Optional[Dict[str, Any]]:
        """Gets trace metadata and raw spans."""
        trace_meta = None
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("SELECT * FROM tracing.traces WHERE trace_id = $1;", trace_id)
                    if row:
                        trace_meta = dict(row)
            except Exception as e:
                logger.error(f"Error fetching trace {trace_id}: {e}")

        if not trace_meta:
            trace_meta = _MEM_TRACES.get(trace_id)

        if not trace_meta:
            return None

        # Fetch ClickHouse spans
        spans = []
        if db_manager.ch_client:
            try:
                res = db_manager.ch_client.query(
                    f"SELECT * FROM spans WHERE trace_id = '{trace_id}' ORDER BY timestamp ASC;"
                )
                for row in res.named_results():
                    spans.append(row)
            except Exception as e:
                logger.warning(f"Error querying spans from ClickHouse: {e}")

        if not spans:
            spans = _MEM_SPANS.get(trace_id, [])

        return {
            "metadata": trace_meta,
            "spans": spans,
            "span_count": len(spans)
        }

    async def list_sessions(
        self,
        project_id: Optional[UUID] = None,
        agent_version_id: Optional[UUID] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Lists sessions from PostgreSQL."""
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    query = "SELECT * FROM tracing.sessions WHERE 1=1"
                    args = []
                    idx = 1
                    if project_id:
                        query += f" AND project_id = ${idx}"
                        args.append(project_id)
                        idx += 1
                    if agent_version_id:
                        query += f" AND agent_version_id = ${idx}"
                        args.append(agent_version_id)
                        idx += 1
                    query += f" ORDER BY created_at DESC LIMIT ${idx} OFFSET ${idx+1};"
                    args.extend([limit, offset])
                    rows = await conn.fetch(query, *args)
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error querying sessions: {e}")
        res = list(_MEM_SESSIONS.values())
        if project_id:
            res = [r for r in res if r.get("project_id") == str(project_id)]
        if agent_version_id:
            res = [r for r in res if r.get("agent_version_id") == str(agent_version_id)]
        return res[offset:offset+limit]

    async def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Fetches session metadata, trace metadata, and reconstructed trajectory."""
        session_meta = None
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("SELECT * FROM tracing.sessions WHERE id = $1;", UUID(session_id))
                    if row:
                        session_meta = dict(row)
            except Exception as e:
                logger.error(f"Error fetching session {session_id}: {e}")

        if not session_meta:
            session_meta = _MEM_SESSIONS.get(session_id)

        if not session_meta:
            return None

        trace_id = session_meta.get("trace_id")
        trace_data = await self.get_trace(trace_id) if trace_id else None
        spans = trace_data.get("spans", []) if trace_data else []

        # Reconstruct canonical trajectory from spans
        trajectory = reconstruct_trajectory(spans)

        return {
            "session": session_meta,
            "trace": trace_data.get("metadata") if trace_data else None,
            "trajectory": trajectory.model_dump(mode="json"),
            "events_count": len(trajectory.events),
            "is_complete": trajectory.is_complete
        }


trace_service = TraceService()
