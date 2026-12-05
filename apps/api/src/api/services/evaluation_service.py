import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from traject_evaluator_sdk.evaluators import (
    BUILTIN_EVALUATORS,
)
from traject_regression import collect_case_scores
from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.serialization import json_dumps
from traject_trajectory.reconstruction import SessionTrajectory

from api.config import settings
from api.core.database import db_manager
from api.core.metrics import evaluation_duration, evaluator_runs, judge_latency
from api.services.dataset_service import dataset_service
from api.services.trace_service import trace_service

logger = logging.getLogger("traject.services.evaluation")


def compute_evaluator_config_hash(
    code_ref: Optional[str],
    config: Optional[Dict[str, Any]],
    prompt_template: Optional[str],
    rubric: Optional[Dict[str, Any]],
    model_provider: Optional[str],
    model_name: Optional[str],
    temperature: Optional[float] = None,
) -> str:
    """Fingerprints an evaluator version so a run is reproducible (FR-14).

    DATABASE_DESIGN.md §4 marks `config_hash` NOT NULL: it is what proves two
    runs used identical evaluator configuration.
    """
    material = json_dumps({
        "code_ref": code_ref or "",
        "config": config or {},
        "prompt_template": prompt_template or "",
        "rubric": rubric or {},
        "model_provider": model_provider or "",
        "model_name": model_name or "",
        "temperature": temperature,
    })
    return hashlib.sha256(material.encode("utf-8")).hexdigest()

# In-memory fallback stores for testing
_MEM_EVALUATORS: Dict[str, Dict[str, Any]] = {}
_MEM_EVALUATOR_VERSIONS: Dict[str, Dict[str, Any]] = {}
_MEM_RUNS: Dict[str, Dict[str, Any]] = {}
_MEM_RUN_EVALUATORS: Dict[str, List[Dict[str, Any]]] = {}
_MEM_RESULTS: Dict[str, List[Dict[str, Any]]] = {}
_MEM_EVIDENCE: Dict[str, List[Dict[str, Any]]] = {}
_MEM_SCHEDULES: Dict[str, Dict[str, Any]] = {}


def _normalize_match_text(value: Any) -> str:
    """Normalizes free-text or dict input into a canonical string for session-to-case matching."""
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("query", "prompt", "text", "input", "message", "user_input"):
            if key in value and isinstance(value[key], str) and value[key].strip():
                value = value[key]
                break
        else:
            value = json.dumps(value, sort_keys=True)
    return " ".join(str(value).strip().lower().split())


class EvaluationService:
    async def ensure_builtin_evaluators(self, project_id: UUID):
        """Ensures standard built-in evaluators exist for a project."""
        builtins = [
            ("Trajectory Matcher", "Evaluates tool sequence against golden trajectory", "DETERMINISTIC", "trajectory_match"),
            ("Exact Match", "Compares final agent output against expected ground truth", "DETERMINISTIC", "exact_match"),
            ("Safety & Policy", "Scans prompt injection markers and disallowed tools", "DETERMINISTIC", "safety_policy"),
            ("Tool Correctness", "Checks tool execution errors and argument integrity", "DETERMINISTIC", "tool_correctness"),
            ("JSON Schema", "Validates final output JSON structure and required keys", "DETERMINISTIC", "json_schema"),
            ("Latency Budget", "Checks session latency against configured budget", "DETERMINISTIC", "latency"),
            ("Token & Cost Budget", "Checks token usage and estimated cost against budget", "DETERMINISTIC", "token_cost"),
            ("Custom Rule", "Validates trajectories against declarative non-executable JSON rules", "DETERMINISTIC", "custom_rule"),
            ("LLM Judge", "Model-graded evaluation against rubric criteria", "LLM_JUDGE", "llm_judge"),
        ]
        for name, desc, etype, code_ref in builtins:
            eval_id = uuid4()
            ver_id = uuid4()
            if db_manager.pg_pool:
                async with db_manager.pg_pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO evaluation.evaluators (id, project_id, name, description, evaluator_type, is_builtin)
                        VALUES ($1, $2, $3, $4, $5::evaluation.evaluator_type, true)
                        ON CONFLICT (project_id, name) DO NOTHING;
                    """, eval_id, project_id, name, desc, etype)

                    row = await conn.fetchrow("""
                        SELECT id FROM evaluation.evaluators WHERE project_id = $1 AND name = $2;
                    """, project_id, name)
                    if row:
                        e_id = row["id"]
                        await conn.execute("""
                            INSERT INTO evaluation.evaluator_versions (
                                id, evaluator_id, version, code_ref, config_hash
                            ) VALUES ($1, $2, 1, $3, $4)
                            ON CONFLICT (evaluator_id, version) DO NOTHING;
                        """, ver_id, e_id, code_ref,
                        compute_evaluator_config_hash(code_ref, {}, None, None, None, None))
            else:
                existing = next(
                    (e for e in _MEM_EVALUATORS.values()
                     if e.get("project_id") == str(project_id) and e.get("name") == name),
                    None,
                )
                if not existing:
                    _MEM_EVALUATORS[str(eval_id)] = {
                        "id": str(eval_id),
                        "project_id": str(project_id),
                        "name": name,
                        "description": desc,
                        "evaluator_type": etype,
                        "is_builtin": True
                    }
                    _MEM_EVALUATOR_VERSIONS[str(ver_id)] = {
                        "id": str(ver_id),
                        "evaluator_id": str(eval_id),
                        "version": 1,
                        "code_ref": code_ref,
                        "config": {},
                        "config_hash": compute_evaluator_config_hash(code_ref, {}, None, None, None, None),
                    }

    async def list_evaluators(
        self,
        project_id: Optional[UUID] = None,
        workspace_ids: Optional[List[UUID]] = None,
    ) -> List[Dict[str, Any]]:
        """Lists evaluators and their versions, ensuring built-ins exist when a project is given."""
        if project_id:
            await self.ensure_builtin_evaluators(project_id)

        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                query = "SELECT e.* FROM evaluation.evaluators e JOIN core.projects p ON p.id = e.project_id WHERE 1=1"
                args: List[Any] = []
                idx = 1
                if workspace_ids is not None:
                    query += f" AND p.workspace_id = ANY(${idx}::uuid[])"
                    args.append(workspace_ids)
                    idx += 1
                if project_id:
                    query += f" AND e.project_id = ${idx}"
                    args.append(project_id)
                query += " ORDER BY e.is_builtin DESC, e.name ASC;"
                rows = await conn.fetch(query, *args)
                evaluators = [dict(r) for r in rows]
                if not evaluators:
                    return []
                eval_ids = [UUID(str(e["id"])) for e in evaluators]
                ver_rows = await conn.fetch(
                    "SELECT * FROM evaluation.evaluator_versions WHERE evaluator_id = ANY($1::uuid[]) ORDER BY version DESC;",
                    eval_ids,
                )
                versions_by_eval: Dict[str, List[Dict[str, Any]]] = {}
                for vr in ver_rows:
                    vdict = dict(vr)
                    versions_by_eval.setdefault(str(vdict["evaluator_id"]), []).append(vdict)
                for ev in evaluators:
                    ev["versions"] = versions_by_eval.get(str(ev["id"]), [])
                return evaluators

        evals = list(_MEM_EVALUATORS.values())
        if project_id:
            evals = [e for e in evals if e.get("project_id") == str(project_id)]
        result = []
        for ev in evals:
            ev_copy = dict(ev)
            ev_copy["versions"] = [
                v for v in _MEM_EVALUATOR_VERSIONS.values()
                if str(v.get("evaluator_id")) == str(ev["id"])
            ]
            result.append(ev_copy)
        return result

    async def create_evaluator(
        self,
        project_id: UUID,
        name: str,
        evaluator_type: str,
        description: Optional[str] = None,
        is_builtin: bool = False
    ) -> Dict[str, Any]:
        eval_id = uuid4()
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO evaluation.evaluators (id, project_id, name, description, evaluator_type, is_builtin)
                    VALUES ($1, $2, $3, $4, $5::evaluation.evaluator_type, $6)
                    RETURNING *;
                """, eval_id, project_id, name, description, evaluator_type, is_builtin)
                return dict(row)

        res = {
            "id": str(eval_id),
            "project_id": str(project_id),
            "name": name,
            "description": description,
            "evaluator_type": evaluator_type,
            "is_builtin": is_builtin
        }
        _MEM_EVALUATORS[str(eval_id)] = res
        return res

    async def create_evaluator_version(
        self,
        evaluator_id: UUID,
        version: int,
        code_ref: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
        prompt_template: Optional[str] = None,
        rubric: Optional[Dict[str, Any]] = None,
        model_provider: Optional[str] = None,
        model_name: Optional[str] = None,
        temperature: Optional[float] = None
    ) -> Dict[str, Any]:
        ver_id = uuid4()
        cfg = config or {}
        config_hash = compute_evaluator_config_hash(
            code_ref, cfg, prompt_template, rubric, model_provider, model_name, temperature
        )
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO evaluation.evaluator_versions (
                        id, evaluator_id, version, code_ref, config, prompt_template, rubric,
                        model_provider, model_name, temperature, config_hash
                    ) VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7::jsonb, $8, $9, $10, $11)
                    RETURNING *;
                """, ver_id, evaluator_id, version, code_ref, cfg, prompt_template,
                rubric, model_provider, model_name, temperature, config_hash)
                return dict(row)

        res = {
            "id": str(ver_id),
            "evaluator_id": str(evaluator_id),
            "version": version,
            "code_ref": code_ref,
            "config": cfg,
            "prompt_template": prompt_template,
            "rubric": rubric,
            "model_provider": model_provider,
            "model_name": model_name,
            "temperature": temperature,
            "config_hash": config_hash
        }
        _MEM_EVALUATOR_VERSIONS[str(ver_id)] = res
        return res

    async def get_evaluator_version(self, evaluator_version_id: UUID | str) -> Optional[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT * FROM evaluation.evaluator_versions WHERE id = $1;",
                    UUID(str(evaluator_version_id)),
                )
                return dict(row) if row else None
        return _MEM_EVALUATOR_VERSIONS.get(str(evaluator_version_id))

    async def _resolve_evaluator_configs(
        self, evaluator_configs: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Loads stored evaluator version metadata and rejects unknown/conflicting configs."""
        resolved: List[Dict[str, Any]] = []
        for ec in evaluator_configs:
            ev_ver_id = ec.get("evaluator_version_id")
            stored = await self.get_evaluator_version(ev_ver_id) if ev_ver_id else None

            req_code_ref = ec.get("code_ref")
            stored_code_ref = stored.get("code_ref") if stored else None
            if stored and stored_code_ref and req_code_ref and str(req_code_ref).lower() != str(stored_code_ref).lower():
                raise ValueError(
                    f"Conflicting code_ref '{req_code_ref}' for evaluator_version_id '{ev_ver_id}' "
                    f"(stored code_ref is '{stored_code_ref}')"
                )

            code_ref = stored_code_ref or req_code_ref or ec.get("evaluator_type")
            if not code_ref or str(code_ref).lower() not in BUILTIN_EVALUATORS:
                raise ValueError(f"Unknown evaluator code_ref '{code_ref}'")

            merged_cfg: Dict[str, Any] = {}
            if stored:
                if isinstance(stored.get("config"), dict):
                    merged_cfg.update(stored["config"])
                if stored.get("prompt_template"):
                    merged_cfg["prompt_template"] = stored["prompt_template"]
                if stored.get("rubric"):
                    merged_cfg["rubric"] = stored["rubric"]
                if stored.get("model_provider"):
                    merged_cfg["model_provider"] = stored["model_provider"]
                if stored.get("model_name"):
                    merged_cfg["model_name"] = stored["model_name"]
                if stored.get("temperature") is not None:
                    merged_cfg["temperature"] = float(stored["temperature"])

            if isinstance(ec.get("config"), dict):
                merged_cfg.update(ec["config"])

            resolved.append({
                **ec,
                "code_ref": str(code_ref).lower(),
                "config": merged_cfg,
            })
        return resolved

    async def trigger_evaluation_run(
        self,
        project_id: UUID,
        dataset_version_id: UUID,
        agent_version_id: UUID,
        evaluator_configs: List[Dict[str, Any]],
        name: Optional[str] = None,
        trigger: str = "MANUAL",
        run_type: str = "CANDIDATE",
        baseline_run_id: Optional[UUID] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates an evaluation run, links evaluators with weights, and enqueues or executes it."""
        evaluator_configs = await self._resolve_evaluator_configs(evaluator_configs)
        if idempotency_key:
            if db_manager.pg_pool:
                async with db_manager.pg_pool.acquire() as conn:
                    existing = await conn.fetchrow("""
                        SELECT * FROM evaluation.evaluation_runs
                        WHERE project_id = $1 AND idempotency_key = $2;
                    """, project_id, idempotency_key)
                    if existing:
                        return dict(existing)
            else:
                for r in _MEM_RUNS.values():
                    if r.get("project_id") == str(project_id) and r.get("idempotency_key") == idempotency_key:
                        return r

        run_id = uuid4()
        run_name = name or f"Eval Run {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}"

        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                async with conn.transaction():
                    row = await conn.fetchrow("""
                        INSERT INTO evaluation.evaluation_runs (
                            id, project_id, dataset_version_id, agent_version_id,
                            name, trigger, status, run_type, baseline_run_id, idempotency_key
                        ) VALUES ($1, $2, $3, $4, $5, $6, 'PENDING',
                                  $7::evaluation.run_type, $8, $9)
                        RETURNING *;
                    """, run_id, project_id, dataset_version_id, agent_version_id,
                    run_name, trigger, run_type.upper(), baseline_run_id, idempotency_key)

                    for ec in evaluator_configs:
                        ev_id = UUID(str(ec["evaluator_version_id"]))
                        weight = float(ec.get("weight", 1.0))
                        await conn.execute("""
                            INSERT INTO evaluation.evaluation_run_evaluators (
                                id, evaluation_run_id, evaluator_version_id, weight, is_required
                            ) VALUES ($1, $2, $3, $4, $5);
                        """, uuid4(), run_id, ev_id, weight, bool(ec.get("is_required", False)))
            run_record = dict(row)
        else:
            run_record = {
                "id": str(run_id),
                "project_id": str(project_id),
                "dataset_version_id": str(dataset_version_id),
                "agent_version_id": str(agent_version_id),
                "name": run_name,
                "trigger": trigger,
                "run_type": run_type.upper(),
                "baseline_run_id": str(baseline_run_id) if baseline_run_id else None,
                "idempotency_key": idempotency_key,
                "status": "PENDING",
                "overall_score": None,
                "is_regression": False,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            _MEM_RUNS[str(run_id)] = run_record
            _MEM_RUN_EVALUATORS[str(run_id)] = evaluator_configs

        if db_manager.redis_client:
            await db_manager.redis_client.xadd(
                settings.REDIS_EVAL_STREAM_KEY,
                {
                    "run_id": str(run_id),
                    "project_id": str(project_id),
                    "dataset_version_id": str(dataset_version_id),
                    "agent_version_id": str(agent_version_id),
                    "evaluators": json_dumps(evaluator_configs),
                    "attempt": "1",
                },
            )
            return run_record

        # Offline unit-test mode without Redis: execute inline
        completed_run = await self.execute_evaluation_run(
            run_id=run_id,
            dataset_version_id=dataset_version_id,
            agent_version_id=agent_version_id,
            evaluator_configs=evaluator_configs
        )

        return completed_run

    async def _resolve_session_trajectories(
        self,
        sessions: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Attaches the reconstructed trajectory to each candidate session.

        `trace_service.list_sessions()` returns `tracing.sessions` metadata rows
        only. The observed tool/LLM sequence has to be rebuilt from the span
        store, which `trace_service.get_session()` already does — this reuses
        that path rather than duplicating reconstruction logic.
        """
        resolved: List[Dict[str, Any]] = []
        for s in sessions:
            session_id = str(s.get("id"))
            trajectory: Optional[SessionTrajectory] = None

            detail = await trace_service.get_session(session_id)
            if detail and detail.get("trajectory"):
                try:
                    trajectory = SessionTrajectory(**detail["trajectory"])
                except Exception as e:
                    logger.error(f"Could not parse trajectory for session {session_id}: {e}")

            if trajectory is None:
                logger.warning(
                    f"Session {session_id} has no reconstructable trajectory; skipping it "
                    f"as an evaluation target"
                )
                continue

            case_ids = set()
            input_texts = set()
            for event in trajectory.events:
                meta = event.metadata or {}
                tag = meta.get("traject.case_id")
                if tag:
                    case_ids.add(str(tag))
                for attr_key in ("input.text", "gen_ai.prompt", "input", "user_input"):
                    if meta.get(attr_key):
                        norm = _normalize_match_text(meta[attr_key])
                        if norm:
                            input_texts.add(norm)
                if event.arguments and isinstance(event.arguments, dict):
                    for arg_key in ("query", "prompt", "text", "input"):
                        if event.arguments.get(arg_key):
                            norm = _normalize_match_text(event.arguments[arg_key])
                            if norm:
                                input_texts.add(norm)

            resolved.append({
                "id": session_id,
                "session": s,
                "trajectory": trajectory,
                "case_ids": case_ids,
                "input_texts": input_texts,
            })
        return resolved

    async def execute_evaluation_run(
        self,
        run_id: UUID,
        dataset_version_id: UUID,
        agent_version_id: UUID,
        evaluator_configs: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        try:
            return await self._execute_evaluation_run(
                run_id, dataset_version_id, agent_version_id, evaluator_configs
            )
        except Exception:
            completed_at = datetime.now(timezone.utc)
            if db_manager.pg_pool:
                async with db_manager.pg_pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE evaluation.evaluation_runs SET status = 'FAILED', "
                        "completed_at = $2 WHERE id = $1;",
                        run_id, completed_at,
                    )
            elif str(run_id) in _MEM_RUNS:
                _MEM_RUNS[str(run_id)].update(status="FAILED", completed_at=completed_at.isoformat())
            raise

    async def _execute_evaluation_run(
        self,
        run_id: UUID,
        dataset_version_id: UUID,
        agent_version_id: UUID,
        evaluator_configs: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Executes all evaluators across all cases in the dataset version, writes evidence, and calculates composite score."""
        start_time = datetime.now(timezone.utc)
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(
                        "UPDATE evaluation.evaluation_runs SET status = 'RUNNING', started_at = $2 WHERE id = $1;",
                        run_id, start_time,
                    )
                    # Clear any partial results from a prior failed/interrupted attempt so retries are idempotent.
                    await conn.execute(
                        "DELETE FROM evaluation.evaluation_evidence WHERE evaluation_result_id IN "
                        "(SELECT id FROM evaluation.evaluation_results WHERE evaluation_run_id = $1);",
                        run_id,
                    )
                    await conn.execute(
                        "DELETE FROM evaluation.evaluation_results WHERE evaluation_run_id = $1;",
                        run_id,
                    )
        elif str(run_id) in _MEM_RUNS:
            _MEM_RUNS[str(run_id)].update(status="RUNNING", started_at=start_time.isoformat())
            _MEM_RESULTS.pop(str(run_id), None)

        cases = await dataset_service.get_version_cases(str(dataset_version_id))
        sessions = []
        page_size = 100
        while True:
            page = await trace_service.list_sessions(
                agent_version_id=agent_version_id, limit=page_size, offset=len(sessions)
            )
            sessions.extend(page)
            if len(page) < page_size:
                break

        # Resolve the real reconstructed trajectory for every candidate session.
        # `tracing.sessions` rows carry metadata only; the observed tool/LLM
        # sequence lives in the span store and is rebuilt by
        # trace_service.get_session(), which is the single reconstruction path.
        resolved_sessions = await self._resolve_session_trajectories(sessions)

        # Map dataset case_key -> resolved session using the traject.case_id tag,
        # falling back to unambiguous normalized input text matching for production traces.
        session_map: Dict[str, Dict[str, Any]] = {}
        input_session_map: Dict[str, Optional[Dict[str, Any]]] = {}
        ambiguous_inputs: set[str] = set()
        for resolved in resolved_sessions:
            for case_id_tag in resolved["case_ids"]:
                session_map.setdefault(case_id_tag, resolved)
            for norm_text in resolved.get("input_texts", ()):
                if norm_text in ambiguous_inputs:
                    continue
                if norm_text in input_session_map and input_session_map[norm_text]["id"] != resolved["id"]:
                    input_session_map.pop(norm_text, None)
                    ambiguous_inputs.add(norm_text)
                else:
                    input_session_map[norm_text] = resolved

        matched_session_ids: set[str] = set()
        all_results: List[Dict[str, Any]] = []

        resolved_configs = await self._resolve_evaluator_configs(evaluator_configs)
        for ec in resolved_configs:
            eval_ver_id = ec.get("evaluator_version_id")
            code_ref = ec["code_ref"]
            weight = float(ec.get("weight", 1.0))
            is_required = bool(ec.get("is_required", False))
            config = ec.get("config", {})

            # Instantiate evaluator (unknown code_refs were already rejected)
            evaluator_cls = BUILTIN_EVALUATORS[str(code_ref).lower()]
            evaluator_instance = evaluator_cls(config=config)

            for case in cases:
                case_key = case.get("case_key", "default")
                matched_session = session_map.get(case_key)
                if matched_session is None:
                    norm_case_input = _normalize_match_text(case.get("input"))
                    if norm_case_input:
                        matched_session = input_session_map.get(norm_case_input)
                session_id = matched_session["id"] if matched_session else None
                if session_id:
                    matched_session_ids.add(session_id)

                if matched_session is None:
                    eval_result = EvaluationResultSchema(
                        status=ResultStatus.SKIPPED, metadata={"reason": "no_matching_session"}
                    )
                else:
                    reference = {key: case.get(key) for key in (
                        "input", "expected_output", "expected_trajectory", "constraints"
                    )}
                    try:
                        eval_result = await evaluator_instance.evaluate(
                            matched_session["trajectory"], reference=reference
                        )
                    except Exception:
                        evaluator_runs.labels(evaluator=str(code_ref), outcome="error").inc()
                        logger.exception("Evaluator %s raised on case %s", code_ref, case_key)
                        raise

                evaluator_runs.labels(
                    evaluator=str(code_ref), outcome=eval_result.status.value.lower()
                ).inc()
                grader = (eval_result.metadata or {}).get("grader")
                if grader:
                    judge_latency.labels(grader=str(grader)).observe(
                        (eval_result.duration_ms or 0) / 1000.0
                    )
                # Persist evaluation result
                result_id = uuid4()
                res_record = {
                    "id": str(result_id),
                    "evaluation_run_id": str(run_id),
                    "session_id": session_id,
                    "evaluator_version_id": str(eval_ver_id),
                    "dataset_case_id": str(case["id"]),
                    "case_key": case_key,
                    "weight": weight,
                    "is_required": is_required,
                    "score": eval_result.score,
                    "status": eval_result.status.value,
                    "duration_ms": eval_result.duration_ms,
                    "metadata": eval_result.metadata,
                    "evidence": [e.model_dump() for e in eval_result.evidence]
                }
                all_results.append(res_record)
                if db_manager.pg_pool:
                    async with db_manager.pg_pool.acquire() as conn:
                        async with conn.transaction():
                            await conn.execute("""
                                INSERT INTO evaluation.evaluation_results (
                                    id, evaluation_run_id, session_id, evaluator_version_id,
                                    dataset_case_id, score, status, duration_ms, metadata
                                ) VALUES ($1, $2, $3, $4, $5, $6,
                                          $7::evaluation.result_status, $8, $9::jsonb);
                            """, result_id, run_id, UUID(session_id) if session_id else None,
                            UUID(str(eval_ver_id)),
                            UUID(str(case.get("id"))) if case.get("id") else None,
                            eval_result.score, eval_result.status.value, eval_result.duration_ms,
                            eval_result.metadata)

                            for ev_item in eval_result.evidence:
                                await conn.execute("""
                                    INSERT INTO evaluation.evaluation_evidence (
                                        id, evaluation_result_id, evidence_type, span_id, field_path,
                                        expected_value, actual_value, message
                                    ) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8);
                                """, uuid4(), result_id, ev_item.evidence_type.value, ev_item.span_id,
                                ev_item.field_path, ev_item.expected_value,
                                ev_item.actual_value, ev_item.message)

        case_scores = collect_case_scores(all_results)
        overall_score = round(sum(case_scores) / len(case_scores), 4) if case_scores else None
        if not db_manager.pg_pool:
            _MEM_RESULTS[str(run_id)] = all_results

        end_time = datetime.now(timezone.utc)
        evaluation_duration.observe((end_time - start_time).total_seconds())
        logger.info(
            "Evaluation run completed",
            extra={
                "run_id": str(run_id),
                "agent_version_id": str(agent_version_id),
                "dataset_version_id": str(dataset_version_id),
                "overall_score": overall_score,
                "case_count": len(cases),
            },
        )

        # Persist score & timestamps before regression analysis; mark COMPLETED after
        # regression events and report artifacts are persisted so polling clients
        # never observe COMPLETED before reports/alerts exist.
        unmatched_sessions_count = max(0, len(resolved_sessions) - len(matched_session_ids))
        run_summary = {
            "total_candidate_sessions": len(resolved_sessions),
            "matched_sessions_count": len(matched_session_ids),
            "unmatched_sessions_count": unmatched_sessions_count,
            "total_cases": len(cases),
        }

        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                await conn.execute("""
                    UPDATE evaluation.evaluation_runs SET
                        overall_score = $1,
                        started_at = $2,
                        completed_at = $3,
                        summary = $4::jsonb
                    WHERE id = $5;
                """, overall_score, start_time, end_time, json.dumps(run_summary), run_id)
        else:
            run_record = _MEM_RUNS.get(str(run_id), {})
            run_record.update({
                "overall_score": overall_score,
                "started_at": start_time.isoformat(),
                "completed_at": end_time.isoformat(),
                "summary": run_summary,
            })
            _MEM_RUNS[str(run_id)] = run_record

        # Auto-trigger regression analysis and report generation
        try:
            from api.services.regression_service import regression_service
            await regression_service.analyze_and_report_run(run_id)
        except Exception as e:
            logger.warning(f"Regression analysis error for run {run_id}: {e}")

        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                await conn.execute(
                    "UPDATE evaluation.evaluation_runs SET status = 'COMPLETED' WHERE id = $1;",
                    run_id,
                )
        else:
            _MEM_RUNS.get(str(run_id), {})["status"] = "COMPLETED"

        # Regression analysis can set is_regression on the run, so return the
        # persisted row rather than the pre-analysis snapshot.
        refreshed = await self.get_run(str(run_id))
        return refreshed or _MEM_RUNS.get(str(run_id), {})

    async def list_runs(
        self,
        project_id: Optional[UUID] = None,
        agent_version_id: Optional[UUID] = None,
        workspace_ids: Optional[List[UUID]] = None,
    ) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                query = (
                    "SELECT r.* FROM evaluation.evaluation_runs r "
                    "JOIN core.projects p ON p.id = r.project_id WHERE 1=1"
                )
                args: List[Any] = []
                idx = 1
                if workspace_ids is not None:
                    query += f" AND p.workspace_id = ANY(${idx}::uuid[])"
                    args.append(workspace_ids)
                    idx += 1
                if project_id:
                    query += f" AND r.project_id = ${idx}"
                    args.append(project_id)
                    idx += 1
                if agent_version_id:
                    query += f" AND r.agent_version_id = ${idx}"
                    args.append(agent_version_id)
                    idx += 1
                query += " ORDER BY r.created_at DESC;"
                rows = await conn.fetch(query, *args)
                return [dict(r) for r in rows]

        return list(_MEM_RUNS.values())

    async def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM evaluation.evaluation_runs WHERE id = $1;", UUID(run_id))
                return dict(row) if row else None
        return _MEM_RUNS.get(run_id)

    async def get_run_results(self, run_id: str) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT r.*, re.weight, re.is_required, dc.case_key,
                           json_agg(e.*) FILTER (WHERE e.id IS NOT NULL) AS evidence
                    FROM evaluation.evaluation_results r
                    JOIN evaluation.evaluation_run_evaluators re
                      ON re.evaluation_run_id = r.evaluation_run_id
                     AND re.evaluator_version_id = r.evaluator_version_id
                    LEFT JOIN datasets.dataset_cases dc ON dc.id = r.dataset_case_id
                    LEFT JOIN evaluation.evaluation_evidence e ON e.evaluation_result_id = r.id
                    WHERE r.evaluation_run_id = $1
                    GROUP BY r.id, re.weight, re.is_required, dc.case_key;
                """, UUID(run_id))
                return [dict(r) for r in rows]

        return _MEM_RESULTS.get(run_id, [])

    async def get_run_sessions(self, run_id: str) -> List[Dict[str, Any]]:
        """Returns evaluated sessions and their per-case scores and evidence for a run."""
        results = await self.get_run_results(run_id)
        sessions_by_key: Dict[str, Dict[str, Any]] = {}
        for idx, r in enumerate(results):
            key = str(r.get("session_id") or f"skipped:{r.get('dataset_case_id') or idx}")
            entry = sessions_by_key.setdefault(
                key,
                {
                    "session_id": str(r["session_id"]) if r.get("session_id") else None,
                    "dataset_case_id": str(r["dataset_case_id"]) if r.get("dataset_case_id") else None,
                    "case_key": r.get("case_key"),
                    "results": [],
                    "evidence": [],
                    "status": "PASSED",
                    "score": None,
                },
            )
            entry["results"].append(r)
            for ev in r.get("evidence") or []:
                entry["evidence"].append(ev)

        out = []
        for entry in sessions_by_key.values():
            scores = collect_case_scores(entry["results"])
            entry["score"] = round(scores[0], 4) if scores else None
            statuses = {r.get("status") for r in entry["results"]}
            if "ERROR" in statuses:
                entry["status"] = "ERROR"
            elif "FAILED" in statuses:
                entry["status"] = "FAILED"
            elif statuses == {"SKIPPED"}:
                entry["status"] = "SKIPPED"
            else:
                entry["status"] = "PASSED"
            out.append(entry)
        return out

    async def create_schedule(
        self,
        project_id: UUID,
        dataset_version_id: UUID,
        agent_version_id: UUID,
        name: str,
        cron_expression: str,
        evaluators: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Registers a recurring evaluation schedule for new traces."""
        schedule_id = uuid4()
        now = datetime.now(timezone.utc)
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO evaluation.evaluation_schedules (
                        id, project_id, dataset_version_id, agent_version_id,
                        name, cron_expression, evaluators, is_active, created_at
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, true, $8)
                    RETURNING *;
                """, schedule_id, project_id, dataset_version_id, agent_version_id,
                name, cron_expression, json.dumps(evaluators), now)
                return {k: str(v) if isinstance(v, UUID) else v for k, v in dict(row).items()}

        record = {
            "id": str(schedule_id),
            "project_id": str(project_id),
            "dataset_version_id": str(dataset_version_id),
            "agent_version_id": str(agent_version_id),
            "name": name,
            "cron_expression": cron_expression,
            "evaluators": evaluators,
            "is_active": True,
            "last_run_at": None,
            "created_at": now.isoformat(),
        }
        _MEM_SCHEDULES[str(schedule_id)] = record
        return record

    async def list_schedules(
        self,
        project_id: Optional[UUID] = None,
        workspace_ids: Optional[List[UUID]] = None,
    ) -> List[Dict[str, Any]]:
        """Lists configured evaluation schedules."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                query = (
                    "SELECT s.* FROM evaluation.evaluation_schedules s "
                    "JOIN core.projects p ON p.id = s.project_id WHERE 1=1"
                )
                args: List[Any] = []
                idx = 1
                if workspace_ids is not None:
                    query += f" AND p.workspace_id = ANY(${idx}::uuid[])"
                    args.append(workspace_ids)
                    idx += 1
                if project_id:
                    query += f" AND s.project_id = ${idx}"
                    args.append(project_id)
                    idx += 1
                query += " ORDER BY s.created_at DESC;"
                rows = await conn.fetch(query, *args)
                return [{k: str(v) if isinstance(v, UUID) else v for k, v in dict(r).items()} for r in rows]

        rows = list(_MEM_SCHEDULES.values())
        if project_id:
            rows = [r for r in rows if r["project_id"] == str(project_id)]
        return rows

    async def trigger_schedule(self, schedule_id: str) -> Optional[Dict[str, Any]]:
        """Triggers a scheduled evaluation run immediately and updates last_run_at."""
        schedule: Optional[Dict[str, Any]] = None
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT * FROM evaluation.evaluation_schedules WHERE id = $1;",
                    UUID(schedule_id),
                )
                if row:
                    schedule = dict(row)
        else:
            schedule = _MEM_SCHEDULES.get(schedule_id)

        if not schedule:
            return None

        evaluators_raw = schedule.get("evaluators") or []
        if isinstance(evaluators_raw, str):
            evaluators_raw = json.loads(evaluators_raw)

        run = await self.trigger_evaluation_run(
            project_id=UUID(str(schedule["project_id"])),
            dataset_version_id=UUID(str(schedule["dataset_version_id"])),
            agent_version_id=UUID(str(schedule["agent_version_id"])),
            evaluator_configs=evaluators_raw,
            name=f"Scheduled: {schedule.get('name', 'eval')}",
            trigger="SCHEDULED",
        )
        now = datetime.now(timezone.utc)
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                await conn.execute(
                    "UPDATE evaluation.evaluation_schedules SET last_run_at = $1 WHERE id = $2;",
                    now, UUID(schedule_id),
                )
        elif schedule_id in _MEM_SCHEDULES:
            _MEM_SCHEDULES[schedule_id]["last_run_at"] = now.isoformat()
        return run

    async def trigger_due_schedules(self, min_interval_seconds: int = 3600) -> int:
        """Checks active schedules and triggers any whose interval has elapsed."""
        triggered = 0
        if not db_manager.pg_pool:
            return 0
        async with db_manager.pg_pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT id FROM evaluation.evaluation_schedules
                WHERE is_active = true
                  AND (last_run_at IS NULL OR last_run_at <= now() - ($1 || ' seconds')::interval);
            """, str(min_interval_seconds))
        for r in rows:
            await self.trigger_schedule(str(r["id"]))
            triggered += 1
        return triggered


evaluation_service = EvaluationService()
