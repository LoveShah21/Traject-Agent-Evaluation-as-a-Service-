import hashlib
import json
import logging
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4
from api.core.database import db_manager

logger = logging.getLogger("traject.services.dataset")

# In-memory fallback stores for testing
_MEM_DATASETS: Dict[str, Dict[str, Any]] = {}
_MEM_DATASET_VERSIONS: Dict[str, Dict[str, Any]] = {}
_MEM_DATASET_CASES: Dict[str, List[Dict[str, Any]]] = {}


def compute_manifest_hash(cases: List[Dict[str, Any]]) -> str:
    """Computes a deterministic SHA256 manifest hash over all evaluation cases in a dataset version."""
    hasher = hashlib.sha256()
    sorted_cases = sorted(cases, key=lambda c: str(c.get("case_key", "")))
    for c in sorted_cases:
        item = {
            "case_key": c.get("case_key"),
            "input": c.get("input"),
            "expected_output": c.get("expected_output"),
            "expected_trajectory": c.get("expected_trajectory"),
            "constraints": c.get("constraints", {})
        }
        encoded = json.dumps(item, sort_keys=True, default=str).encode("utf-8")
        hasher.update(encoded)
    return hasher.hexdigest()


class DatasetService:
    async def create_dataset(
        self,
        project_id: UUID,
        name: str,
        description: Optional[str] = None,
        created_by: Optional[UUID] = None
    ) -> Dict[str, Any]:
        """Creates a new dataset container."""
        dataset_id = uuid4()
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("""
                        INSERT INTO datasets.datasets (id, project_id, name, description, created_by)
                        VALUES ($1, $2, $3, $4, $5)
                        RETURNING *;
                    """, dataset_id, project_id, name, description, created_by)
                    return dict(row)
            except Exception as e:
                logger.error(f"Error creating dataset in DB: {e}")

        res = {
            "id": str(dataset_id),
            "project_id": str(project_id),
            "name": name,
            "description": description
        }
        _MEM_DATASETS[str(dataset_id)] = res
        return res

    async def list_datasets(self, project_id: Optional[UUID] = None) -> List[Dict[str, Any]]:
        """Lists datasets for a project."""
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    query = "SELECT * FROM datasets.datasets"
                    args = []
                    if project_id:
                        query += " WHERE project_id = $1"
                        args.append(project_id)
                    query += " ORDER BY created_at DESC;"
                    rows = await conn.fetch(query, *args)
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error listing datasets: {e}")

        if project_id:
            return [d for d in _MEM_DATASETS.values() if d.get("project_id") == str(project_id)]
        return list(_MEM_DATASETS.values())

    async def get_dataset(self, dataset_id: str) -> Optional[Dict[str, Any]]:
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("SELECT * FROM datasets.datasets WHERE id = $1;", UUID(dataset_id))
                    if row:
                        return dict(row)
            except Exception as e:
                logger.error(f"Error getting dataset: {e}")
        return _MEM_DATASETS.get(dataset_id)

    async def create_dataset_version(
        self,
        dataset_id: UUID,
        version: int,
        cases: List[Dict[str, Any]],
        description: Optional[str] = None,
        created_by: Optional[UUID] = None
    ) -> Dict[str, Any]:
        """Creates an immutable snapshot version of a golden dataset with its cases."""
        version_id = uuid4()
        manifest_hash = compute_manifest_hash(cases)

        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    async with conn.transaction():
                        row = await conn.fetchrow("""
                            INSERT INTO datasets.dataset_versions (
                                id, dataset_id, version, description, manifest_hash, created_by
                            ) VALUES ($1, $2, $3, $4, $5, $6)
                            RETURNING *;
                        """, version_id, dataset_id, version, description, manifest_hash, created_by)

                        for case in cases:
                            case_id = uuid4()
                            exp_traj = json.dumps(case.get("expected_trajectory")) if case.get("expected_trajectory") is not None else None
                            constraints = json.dumps(case.get("constraints", {}))
                            meta = json.dumps(case.get("metadata", {}))

                            await conn.execute("""
                                INSERT INTO datasets.dataset_cases (
                                    id, dataset_version_id, case_key, input, expected_output,
                                    expected_trajectory, constraints, metadata
                                ) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8::jsonb);
                            """, case_id, version_id, case["case_key"], case["input"],
                            case.get("expected_output"), exp_traj, constraints, meta)

                        return dict(row)
            except Exception as e:
                logger.error(f"Error creating dataset version in DB: {e}")

        res = {
            "id": str(version_id),
            "dataset_id": str(dataset_id),
            "version": version,
            "description": description,
            "manifest_hash": manifest_hash,
            "case_count": len(cases)
        }
        _MEM_DATASET_VERSIONS[str(version_id)] = res
        _MEM_DATASET_CASES[str(version_id)] = [
            {"id": str(uuid4()), "dataset_version_id": str(version_id), **c} for c in cases
        ]
        return res

    async def get_version_cases(self, version_id: str) -> List[Dict[str, Any]]:
        """Lists cases for a dataset version."""
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    rows = await conn.fetch("""
                        SELECT * FROM datasets.dataset_cases
                        WHERE dataset_version_id = $1
                        ORDER BY case_key ASC;
                    """, UUID(version_id))
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error getting dataset cases: {e}")

        return _MEM_DATASET_CASES.get(version_id, [])


dataset_service = DatasetService()
