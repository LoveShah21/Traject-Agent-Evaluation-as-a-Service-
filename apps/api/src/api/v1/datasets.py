from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.core.security import require_engineer
from api.services.dataset_service import dataset_service

router = APIRouter()


class CreateDatasetRequest(BaseModel):
    project_id: UUID
    name: str
    description: Optional[str] = None


class DatasetCaseInput(BaseModel):
    case_key: str
    input: str
    expected_output: Optional[str] = None
    expected_trajectory: Optional[List[Dict[str, Any]]] = None
    constraints: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class CreateDatasetVersionRequest(BaseModel):
    version: int
    description: Optional[str] = None
    cases: List[DatasetCaseInput]


@router.get("/datasets")
async def list_datasets(project_id: Optional[UUID] = Query(None)):
    """Lists golden datasets."""
    datasets = await dataset_service.list_datasets(project_id=project_id)
    return {"datasets": datasets, "count": len(datasets)}


@router.post("/datasets", dependencies=[Depends(require_engineer)])
async def create_dataset(req: CreateDatasetRequest):
    """Creates a new dataset container."""
    dataset = await dataset_service.create_dataset(
        project_id=req.project_id,
        name=req.name,
        description=req.description
    )
    return dataset


@router.get("/datasets/{dataset_id}")
async def get_dataset(dataset_id: str):
    """Gets dataset details."""
    dataset = await dataset_service.get_dataset(dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found")
    return dataset


@router.get("/datasets/{dataset_id}/versions")
async def list_dataset_versions(dataset_id: str):
    """Lists all immutable versions for a dataset."""
    versions = await dataset_service.list_dataset_versions(dataset_id)
    return {"versions": versions, "count": len(versions)}


@router.post("/datasets/{dataset_id}/versions", dependencies=[Depends(require_engineer)])
async def create_dataset_version(dataset_id: UUID, req: CreateDatasetVersionRequest):
    """Publishes an immutable dataset version with its golden test cases and computes manifest_hash."""
    cases_dict = [c.model_dump() for c in req.cases]
    version = await dataset_service.create_dataset_version(
        dataset_id=dataset_id,
        version=req.version,
        cases=cases_dict,
        description=req.description
    )
    return version


@router.get("/dataset-versions/{version_id}/cases")
async def list_version_cases(version_id: str):
    """Retrieves all golden cases for a specific immutable dataset version."""
    cases = await dataset_service.get_version_cases(version_id)
    return {"cases": cases, "count": len(cases)}
