import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from traject_evaluator_sdk.evaluators import (
    BUILTIN_EVALUATORS,
    TrajectoryEvaluator,
)
from traject_schemas.evaluators import ResultStatus
from traject_schemas.serialization import json_dumps
from traject_trajectory.reconstruction import SessionTrajectory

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


class EvaluationService:
    async def ensure_builtin_evaluators(self, project_id: UUID):
        """Ensures standard built-in evaluators exist for a project."""
        builtins = [
            ("Trajectory Matcher", "Evaluates tool sequence against golden trajectory", "DETERMINISTIC", "trajectory_match"),
            ("Exact Match", "Compares final agent output against expected ground truth", "DETERMINISTIC", "exact_match"),
            ("Safety & Policy", "Scans prompt injection markers and disallowed tools", "DETERMINISTIC", "safety_policy"),
            ("Tool Correctness", "Checks tool execution errors and argument integrity", "DETERMINISTIC", "tool_correctness"),
            ("LLM Judge", "Model-graded evaluation against rubric criteria", "LLM_JUDGE", "llm_judge"),
        ]
        for name, desc, etype, code_ref in builtins:
            eval_id = uuid4()
            ver_id = uuid4()
            if db_manager.pg_pool:
                try:
                    async with db_manager.pg_pool.acquire() as conn:
                        await conn.execute("""
                            INSERT INTO evaluation.evaluators (id, project_id, name, description, evaluator_type, is_builtin)
                            VALUES ($1, $2, $3, $4, $5::evaluation.evaluator_type, true)
                            ON CONFLICT (project_id, name) DO NOTHING;
                        """, eval_id, project_id, name, desc, etype)

                        # Fetch id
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
                except Exception as e:
                    logger.warning(f"Error ensuring builtin evaluator '{name}': {e}")

            # Memory store
            _MEM_EVALUATORS[name] = {
                "id": str(eval_id),
                "project_id": str(project_id),
                "name": name,
                "description": desc,
                "evaluator_type": etype,
                "is_builtin": True
            }
            _MEM_EVALUATOR_VERSIONS[str(eval_id)] = {
                "id": str(ver_id),
                "evaluator_id": str(eval_id),
                "version": 1,
                "code_ref": code_ref,
                "config": {}
            }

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
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("""
                        INSERT INTO evaluation.evaluators (id, project_id, name, description, evaluator_type, is_builtin)
                        VALUES ($1, $2, $3, $4, $5::evaluation.evaluator_type, $6)
                        RETURNING *;
                    """, eval_id, project_id, name, description, evaluator_type, is_builtin)
                    return dict(row)
            except Exception as e:
                logger.error(f"Error creating evaluator: {e}")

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
            try:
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
            except Exception as e:
                logger.error(f"Error creating evaluator version: {e}")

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

    async def trigger_evaluation_run(
        self,
        project_id: UUID,
        dataset_version_id: UUID,
        agent_version_id: UUID,
        evaluator_configs: List[Dict[str, Any]],
        name: Optional[str] = None,
        trigger: str = "MANUAL",
        run_type: str = "CANDIDATE"
    ) -> Dict[str, Any]:
        """Creates an evaluation run, links evaluators with weights, and executes the run."""
        run_id = uuid4()
        run_name = name or f"Eval Run {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}"

        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    async with conn.transaction():
                        await conn.execute("""
                            INSERT INTO evaluation.evaluation_runs (
                                id, project_id, dataset_version_id, agent_version_id,
                                name, trigger, status, run_type
                            ) VALUES ($1, $2, $3, $4, $5, $6, 'PENDING',
                                      $7::evaluation.run_type);
                        """, run_id, project_id, dataset_version_id, agent_version_id,
                        run_name, trigger, run_type.upper())

                        for ec in evaluator_configs:
                            ev_id = UUID(str(ec["evaluator_version_id"]))
                            weight = float(ec.get("weight", 1.0))
                            await conn.execute("""
                                INSERT INTO evaluation.evaluation_run_evaluators (
                                    id, evaluation_run_id, evaluator_version_id, weight, is_required
                                ) VALUES ($1, $2, $3, $4, $5);
                            """, uuid4(), run_id, ev_id, weight, bool(ec.get("is_required", False)))
            except Exception as e:
                logger.error(f"Error creating evaluation run in DB: {e}")

        # Memory store record
        _MEM_RUNS[str(run_id)] = {
            "id": str(run_id),
            "project_id": str(project_id),
            "dataset_version_id": str(dataset_version_id),
            "agent_version_id": str(agent_version_id),
            "name": run_name,
            "trigger": trigger,
            "run_type": run_type.upper(),
            "status": "PENDING",
            "overall_score": None,
            "is_regression": False,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        _MEM_RUN_EVALUATORS[str(run_id)] = evaluator_configs

        # Execute evaluation synchronously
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
            for event in trajectory.events:
                tag = (event.metadata or {}).get("traject.case_id")
                if tag:
                    case_ids.add(str(tag))

            resolved.append({
                "id": session_id,
                "session": s,
                "trajectory": trajectory,
                "case_ids": case_ids,
            })
        return resolved

    async def execute_evaluation_run(
        self,
        run_id: UUID,
        dataset_version_id: UUID,
        agent_version_id: UUID,
        evaluator_configs: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Executes all evaluators across all cases in the dataset version, writes evidence, and calculates composite score."""
        start_time = datetime.now(timezone.utc)
        cases = await dataset_service.get_version_cases(str(dataset_version_id))
        sessions = await trace_service.list_sessions(agent_version_id=agent_version_id)

        # Resolve the real reconstructed trajectory for every candidate session.
        # `tracing.sessions` rows carry metadata only; the observed tool/LLM
        # sequence lives in the span store and is rebuilt by
        # trace_service.get_session(), which is the single reconstruction path.
        resolved_sessions = await self._resolve_session_trajectories(sessions)

        # Map dataset case_key -> resolved session using the traject.case_id tag
        # emitted by the agent on its spans.
        session_map: Dict[str, Dict[str, Any]] = {}
        for resolved in resolved_sessions:
            for case_id_tag in resolved["case_ids"]:
                session_map.setdefault(case_id_tag, resolved)

        default_session = resolved_sessions[0] if resolved_sessions else None

        evaluator_scores_weighted: List[tuple] = []  # (score, weight)
        all_results: List[Dict[str, Any]] = []
        # Cases a required evaluator failed. DATABASE_DESIGN.md §4: a required
        # evaluator failing fails the case regardless of the composite score.
        failed_required_cases: set = set()

        for ec in evaluator_configs:
            eval_ver_id = ec.get("evaluator_version_id")
            code_ref = ec.get("code_ref") or ec.get("evaluator_type") or "trajectory_match"
            weight = float(ec.get("weight", 1.0))
            is_required = bool(ec.get("is_required", False))
            config = ec.get("config", {})

            # Instantiate evaluator
            evaluator_cls = BUILTIN_EVALUATORS.get(str(code_ref).lower(), TrajectoryEvaluator)
            evaluator_instance = evaluator_cls(config=config)

            case_scores = []
            for case in cases:
                case_key = case.get("case_key", "default")
                matched_session = session_map.get(case_key) or default_session

                if matched_session is None:
                    # No observed session exists for this agent version at all.
                    # Evaluate against an empty trajectory rather than inventing
                    # one, so the resulting evidence reflects reality.
                    logger.warning(
                        f"No session found for agent_version {agent_version_id} "
                        f"while evaluating case '{case_key}'; evaluating empty trajectory"
                    )
                    session_id = str(uuid4())
                    trajectory = SessionTrajectory(
                        trace_id="",
                        is_complete=False,
                        events=[],
                        trajectory_hash="",
                        total_spans=0
                    )
                else:
                    session_id = matched_session["id"]
                    trajectory = matched_session["trajectory"]

                ref_payload = {
                    "input": case.get("input"),
                    "expected_output": case.get("expected_output"),
                    "expected_trajectory": case.get("expected_trajectory"),
                    "constraints": case.get("constraints")
                }

                try:
                    eval_result = await evaluator_instance.evaluate(
                        trajectory, reference=ref_payload
                    )
                except Exception as e:
                    evaluator_runs.labels(evaluator=str(code_ref), outcome="error").inc()
                    logger.error(
                        f"Evaluator '{code_ref}' raised on case '{case_key}': {e}",
                        exc_info=True,
                    )
                    raise

                evaluator_runs.labels(
                    evaluator=str(code_ref), outcome=eval_result.status.value.lower()
                ).inc()
                grader = (eval_result.metadata or {}).get("grader")
                if grader:
                    judge_latency.labels(grader=str(grader)).observe(
                        (eval_result.duration_ms or 0) / 1000.0
                    )
                case_scores.append(eval_result.score)
                if is_required and eval_result.status == ResultStatus.FAILED:
                    failed_required_cases.add(case_key)

                # Persist evaluation result
                result_id = uuid4()
                res_record = {
                    "id": str(result_id),
                    "evaluation_run_id": str(run_id),
                    "session_id": str(session_id),
                    "evaluator_version_id": str(eval_ver_id),
                    "dataset_case_id": str(case.get("id", uuid4())),
                    "score": eval_result.score,
                    "status": eval_result.status.value,
                    "duration_ms": eval_result.duration_ms,
                    "metadata": eval_result.metadata,
                    "evidence": [e.model_dump() for e in eval_result.evidence]
                }
                all_results.append(res_record)
                _MEM_RESULTS.setdefault(str(run_id), []).append(res_record)

                if db_manager.pg_pool and matched_session is None:
                    logger.warning(
                        f"Skipping DB persistence of result for case '{case_key}': "
                        f"no tracing.sessions row exists to reference"
                    )
                elif db_manager.pg_pool:
                    try:
                        async with db_manager.pg_pool.acquire() as conn:
                            await conn.execute("""
                                INSERT INTO evaluation.evaluation_results (
                                    id, evaluation_run_id, session_id, evaluator_version_id,
                                    dataset_case_id, score, status, duration_ms, metadata
                                ) VALUES ($1, $2, $3, $4, $5, $6,
                                          $7::evaluation.result_status, $8, $9::jsonb);
                            """, result_id, run_id, UUID(str(session_id)), UUID(str(eval_ver_id)),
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
                    except Exception as e:
                        logger.error(f"Error persisting evaluation result: {e}")

            avg_eval_score = sum(case_scores) / max(len(case_scores), 1)
            evaluator_scores_weighted.append((avg_eval_score, weight))

        # Compute overall composite weighted score: sum(w_i * S_i) / sum(w_i)
        total_weight = sum(w for _, w in evaluator_scores_weighted)
        overall_score = sum(s * w for s, w in evaluator_scores_weighted) / max(total_weight, 1.0)

        # A required evaluator failing zeroes out that case's contribution.
        if failed_required_cases and cases:
            surviving = max(0, len(cases) - len(failed_required_cases))
            overall_score = overall_score * (surviving / len(cases))
            logger.info(
                f"Run {run_id}: {len(failed_required_cases)} case(s) failed a required "
                f"evaluator; composite score scaled to {overall_score:.4f}"
            )
        overall_score = round(overall_score, 4)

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

        # Mark run COMPLETED (Immutable once written per PRD §8)
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    await conn.execute("""
                        UPDATE evaluation.evaluation_runs SET
                            status = 'COMPLETED',
                            overall_score = $1,
                            started_at = $2,
                            completed_at = $3
                        WHERE id = $4;
                    """, overall_score, start_time, end_time, run_id)
            except Exception as e:
                logger.error(f"Error updating run status: {e}")

        # Update in-memory
        run_record = _MEM_RUNS.get(str(run_id), {})
        run_record.update({
            "status": "COMPLETED",
            "overall_score": overall_score,
            "started_at": start_time.isoformat(),
            "completed_at": end_time.isoformat()
        })
        _MEM_RUNS[str(run_id)] = run_record

        # Auto-trigger regression analysis and report generation
        try:
            from api.services.regression_service import regression_service
            await regression_service.analyze_and_report_run(run_id)
        except Exception as e:
            logger.warning(f"Regression analysis error for run {run_id}: {e}")

        # Regression analysis can set is_regression on the run, so return the
        # persisted row rather than the pre-analysis snapshot.
        refreshed = await self.get_run(str(run_id))
        return refreshed or run_record

    async def list_runs(self, project_id: Optional[UUID] = None, agent_version_id: Optional[UUID] = None) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    query = "SELECT * FROM evaluation.evaluation_runs WHERE 1=1"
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
                    query += " ORDER BY created_at DESC;"
                    rows = await conn.fetch(query, *args)
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error querying runs: {e}")

        return list(_MEM_RUNS.values())

    async def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("SELECT * FROM evaluation.evaluation_runs WHERE id = $1;", UUID(run_id))
                    if row:
                        return dict(row)
            except Exception as e:
                logger.error(f"Error getting run: {e}")
        return _MEM_RUNS.get(run_id)

    async def get_run_results(self, run_id: str) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    rows = await conn.fetch("""
                        SELECT r.*, json_agg(e.*) FILTER (WHERE e.id IS NOT NULL) AS evidence
                        FROM evaluation.evaluation_results r
                        LEFT JOIN evaluation.evaluation_evidence e ON e.evaluation_result_id = r.id
                        WHERE r.evaluation_run_id = $1
                        GROUP BY r.id;
                    """, UUID(run_id))
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error querying run results: {e}")

        return _MEM_RESULTS.get(run_id, [])


evaluation_service = EvaluationService()
