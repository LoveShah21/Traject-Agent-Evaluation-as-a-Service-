import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from traject_schemas.events import SpanRecord
from traject_trajectory.normalizer import (
    parse_otlp_resource_spans,
    span_to_clickhouse_record,
)
from traject_trajectory.reconstruction import reconstruct_trajectory

from api.config import settings
from api.core.database import db_manager
from api.core.metrics import ingestion_errors, spans_ingested, traces_ingested
from api.services.project_service import project_service

logger = logging.getLogger("traject.services.trace")

# In-memory fallback caches for testing when DBs are offline
_MEM_TRACES: Dict[str, Dict[str, Any]] = {}
_MEM_SESSIONS: Dict[str, Dict[str, Any]] = {}
_MEM_SPANS: Dict[str, List[Dict[str, Any]]] = {}


class TraceService:
    async def ingest_otlp_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Processes or enqueues an OTLP payload according to INGEST_MODE."""
        flat_spans = parse_otlp_resource_spans(payload)
        if not flat_spans:
            return {
                "status": "EMPTY",
                "message": "No spans found in payload",
                "span_count": 0,
                "traces": []
            }

        trace_ids = list({s["trace_id"] for s in flat_spans if s.get("trace_id")})
        project_label = self._resolve_tag_uuid(
            flat_spans, "traject.project_id", project_service.DEFAULT_PROJECT_ID
        )
        traces_ingested.labels(project_id=str(project_label)).inc(len(trace_ids))
        spans_ingested.labels(project_id=str(project_label)).inc(len(flat_spans))

        if settings.INGEST_MODE.lower() == "queued":
            if not db_manager.redis_client:
                raise RuntimeError("Redis client is not configured for queued ingestion")
            await db_manager.redis_client.xadd(
                settings.REDIS_STREAM_KEY,
                {"payload": json.dumps(payload)},
            )
            return {
                "status": "QUEUED",
                "span_count": len(flat_spans),
                "trace_ids": trace_ids,
                "queued_at": datetime.now(timezone.utc).isoformat()
            }

        await self.process_and_store_spans(flat_spans)

        return {
            "status": "INGESTED",
            "span_count": len(flat_spans),
            "trace_ids": trace_ids,
            "ingested_at": datetime.now(timezone.utc).isoformat()
        }

    @staticmethod
    def _span_tag(span: Dict[str, Any], key: str) -> Optional[str]:
        """Reads a traject.* tag from a span's attributes or resource attributes."""
        for source in ("attributes", "resource_attributes"):
            attrs = span.get(source) or {}
            if isinstance(attrs, str):
                try:
                    attrs = json.loads(attrs)
                except Exception:
                    attrs = {}
            value = attrs.get(key)
            if value:
                return str(value)
        return None

    @classmethod
    def _resolve_tag_uuid(
        cls,
        spans: List[Dict[str, Any]],
        key: str,
        default: UUID
    ) -> UUID:
        """Finds a UUID-valued tag across every span of a trace, not just the first.

        Which span lands first depends on collector batching, and only some
        spans carry every tag, so scanning the whole trace is what makes the
        result stable.
        """
        for span in spans:
            raw = cls._span_tag(span, key)
            if not raw:
                continue
            try:
                return UUID(raw)
            except Exception:
                continue
        return default

    def _all_spans_for_trace(
        self,
        trace_id: str,
        batch_spans: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Returns every span stored for a trace, falling back to the current batch."""
        if db_manager.ch_client:
            res = db_manager.ch_client.query(
                "SELECT * FROM spans WHERE trace_id = %(tid)s "
                "ORDER BY if(start_time_ns > 0, start_time_ns, toInt64(toUnixTimestamp64Nano(toDateTime64(start_time, 9)))) ASC, span_id ASC",
                parameters={"tid": trace_id},
            )
            rows = self._dedupe_spans(res.named_results())
            return rows if rows else batch_spans

        stored = _MEM_SPANS.get(trace_id)
        return self._dedupe_spans(stored) if stored else batch_spans

    @staticmethod
    def _dedupe_spans(spans: Any) -> List[Dict[str, Any]]:
        """Collapses re-delivered spans by span_id, keeping first-seen order."""
        seen = set()
        unique: List[Dict[str, Any]] = []
        for span in spans:
            span_id = str(span.get("span_id", ""))
            if span_id and span_id in seen:
                continue
            if span_id:
                seen.add(span_id)
            unique.append(span)
        return unique

    async def _resolve_session_id(
        self,
        trace_id: str,
        spans: List[Dict[str, Any]]
    ) -> UUID:
        """Resolves the stable session id for a trace.

        Preference order: the `traject.session_id` tag the agent emitted, then
        any session row already recorded for this trace, then a new id. Without
        this a trace split across collector batches produces one session row per
        batch.
        """
        for span in spans:
            raw = self._span_tag(span, "traject.session_id")
            if raw:
                try:
                    return UUID(raw)
                except Exception:
                    continue

        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                existing = await conn.fetchval(
                    "SELECT id FROM tracing.sessions WHERE trace_id = $1 ORDER BY created_at ASC LIMIT 1;",
                    trace_id,
                )
                if existing:
                    return existing
            return uuid4()

        for existing_id, sess in _MEM_SESSIONS.items():
            if sess.get("trace_id") == trace_id:
                return UUID(existing_id)

        return uuid4()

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
                        r.event_type, r.start_time, r.end_time, r.start_time_ns, r.end_time_ns, r.duration_ms,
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
                    "event_type", "start_time", "end_time", "start_time_ns", "end_time_ns", "duration_ms",
                    "model_provider", "model_name", "tool_name", "tool_arguments",
                    "tool_result", "input_tokens", "output_tokens", "total_tokens",
                    "estimated_cost", "status", "error_type", "error_message",
                    "attributes", "events", "resource_attributes"
                ]
                db_manager.ch_client.insert("spans", rows_to_insert, column_names=column_names)
                logger.info(f"Inserted {len(rows_to_insert)} spans into ClickHouse")
            except Exception:
                ingestion_errors.labels(stage="clickhouse_insert").inc()
                raise
        else:
            for span in flat_spans:
                tid = span["trace_id"]
                _MEM_SPANS.setdefault(tid, []).append(span)

        # 2. Process each trace in PostgreSQL
        for trace_id, batch_spans in spans_by_trace.items():
            # A collector batches spans, so one trace can arrive across several
            # requests. Rebuild the trace from every span stored so far rather
            # than from just this batch, otherwise span_count, trajectory_hash
            # and completeness all describe a fragment.
            trace_spans = self._all_spans_for_trace(trace_id, batch_spans)
            trajectory = reconstruct_trajectory(trace_spans)

            project_id = self._resolve_tag_uuid(
                trace_spans, "traject.project_id", project_service.DEFAULT_PROJECT_ID
            )
            agent_version_id = self._resolve_tag_uuid(
                trace_spans, "traject.agent_version_id", project_service.DEFAULT_AGENT_VERSION_ID
            )
            session_id = await self._resolve_session_id(trace_id, trace_spans)

            start_time = trajectory.start_time or datetime.now(timezone.utc)
            end_time = trajectory.end_time or start_time

            # PostgreSQL insertion / update
            if db_manager.pg_pool:
                try:
                    await project_service.ensure_defaults()
                    async with db_manager.pg_pool.acquire() as conn:
                        # One transaction: a reader must never observe a trace
                        # row before its session exists and has been backfilled.
                        async with conn.transaction():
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

                            # 2. Upsert into tracing.sessions without forking a trace across collector batches
                            existing_sess_id = await conn.fetchval(
                                "SELECT id FROM tracing.sessions WHERE trace_id = $1 LIMIT 1;",
                                trace_id,
                            )
                            if existing_sess_id:
                                session_id = existing_sess_id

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
                except Exception:
                    ingestion_errors.labels(stage="postgres_persist").inc()
                    raise

                logger.info(
                    "Trace normalized",
                    extra={
                        "project_id": str(project_id),
                        "agent_version_id": str(agent_version_id),
                        "trace_id": trace_id,
                        "session_id": str(session_id),
                        "span_count": len(trace_spans),
                    },
                )
            else:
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
        workspace_ids: Optional[List[UUID]] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Lists traces matching filters."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                query = (
                    "SELECT t.* FROM tracing.traces t "
                    "JOIN core.projects p ON p.id = t.project_id WHERE 1=1"
                )
                args = []
                idx = 1
                if workspace_ids is not None:
                    query += f" AND p.workspace_id = ANY(${idx}::uuid[])"
                    args.append(workspace_ids)
                    idx += 1
                if project_id:
                    query += f" AND t.project_id = ${idx}"
                    args.append(project_id)
                    idx += 1
                if agent_version_id:
                    query += f" AND t.agent_version_id = ${idx}"
                    args.append(agent_version_id)
                    idx += 1
                query += f" ORDER BY t.created_at DESC LIMIT ${idx} OFFSET ${idx+1};"
                args.extend([limit, offset])
                rows = await conn.fetch(query, *args)
                return [dict(r) for r in rows]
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
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM tracing.traces WHERE trace_id = $1;", trace_id)
                if row:
                    trace_meta = dict(row)
        else:
            trace_meta = _MEM_TRACES.get(trace_id)

        if not trace_meta:
            return None

        # Fetch ClickHouse spans
        spans = []
        if db_manager.ch_client:
            res = db_manager.ch_client.query(
                "SELECT * FROM spans WHERE trace_id = %(tid)s "
                "ORDER BY if(start_time_ns > 0, start_time_ns, toInt64(toUnixTimestamp64Nano(toDateTime64(timestamp, 9)))) ASC, span_id ASC",
                parameters={"tid": trace_id},
            )
            for row in res.named_results():
                spans.append(row)
        else:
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
        workspace_ids: Optional[List[UUID]] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Lists sessions from PostgreSQL."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                query = (
                    "SELECT s.* FROM tracing.sessions s "
                    "JOIN core.projects p ON p.id = s.project_id WHERE 1=1"
                )
                args = []
                idx = 1
                if workspace_ids is not None:
                    query += f" AND p.workspace_id = ANY(${idx}::uuid[])"
                    args.append(workspace_ids)
                    idx += 1
                if project_id:
                    query += f" AND s.project_id = ${idx}"
                    args.append(project_id)
                    idx += 1
                if agent_version_id:
                    query += f" AND s.agent_version_id = ${idx}"
                    args.append(agent_version_id)
                    idx += 1
                query += f" ORDER BY s.created_at DESC LIMIT ${idx} OFFSET ${idx+1};"
                args.extend([limit, offset])
                rows = await conn.fetch(query, *args)
                return [dict(r) for r in rows]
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
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM tracing.sessions WHERE id = $1;", UUID(session_id))
                if row:
                    session_meta = dict(row)
        else:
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
