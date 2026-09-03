from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field
from traject_schemas.evaluators import EvaluationResultSchema
from traject_trajectory.reconstruction import SessionTrajectory


class EvaluatorContext(BaseModel):
    project_id: Optional[str] = None
    agent_version_id: Optional[str] = None
    dataset_version_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class BaseEvaluator(ABC):
    """Abstract base class for all Traject evaluators (deterministic, judge, composite)."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}

    @abstractmethod
    async def evaluate(
        self,
        trajectory: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
        context: Optional[EvaluatorContext] = None
    ) -> EvaluationResultSchema:
        """Evaluates a session trajectory against an optional golden reference."""
        pass
