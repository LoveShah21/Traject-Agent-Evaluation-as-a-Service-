import time
from typing import Any, Dict, Optional
from traject_evaluator_sdk.base import BaseEvaluator, EvaluatorContext
from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_trajectory.matcher import MatchMode, TrajectoryMatcher
from traject_trajectory.reconstruction import SessionTrajectory


class TrajectoryEvaluator(BaseEvaluator):
    """Deterministic Trajectory Evaluator matching session tool sequences against golden trajectories."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        mode_str = self.config.get("mode", "PARTIAL").upper()
        self.mode = MatchMode(mode_str) if mode_str in MatchMode.__members__ else MatchMode.PARTIAL
        self.matcher = TrajectoryMatcher(mode=self.mode)

    async def evaluate(
        self,
        trajectory: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
        context: Optional[EvaluatorContext] = None
    ) -> EvaluationResultSchema:
        start_time = time.time()
        ref = reference or {}
        expected_traj = ref.get("expected_trajectory")
        constraints = ref.get("constraints") or self.config.get("constraints")

        match_res = self.matcher.match(
            trajectory=trajectory,
            expected_trajectory=expected_traj,
            constraints=constraints,
            mode_override=self.mode
        )

        duration_ms = max(0, int((time.time() - start_time) * 1000))

        return EvaluationResultSchema(
            score=match_res.score,
            status=match_res.status,
            duration_ms=duration_ms,
            evidence=match_res.evidence,
            metadata={
                "match_mode": self.mode.value,
                "matched_steps": match_res.matched_steps,
                "expected_steps": match_res.expected_steps,
                "observed_steps": match_res.observed_steps,
                "trajectory_hash": trajectory.trajectory_hash,
            }
        )
