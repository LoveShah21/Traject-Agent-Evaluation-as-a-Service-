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
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO datasets.datasets (id, project_id, name, description, created_by)
                    VALUES ($1, $2, $3, $4, $5)
                    RETURNING *;
                """, dataset_id, project_id, name, description, created_by)
                return dict(row)

        res = {
            "id": str(dataset_id),
            "project_id": str(project_id),
            "name": name,
            "description": description
        }
        _MEM_DATASETS[str(dataset_id)] = res
        return res

    async def list_datasets(
        self,
        project_id: Optional[UUID] = None,
        workspace_ids: Optional[List[UUID]] = None,
    ) -> List[Dict[str, Any]]:
        """Lists datasets for a project or accessible workspaces."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                query = "SELECT d.* FROM datasets.datasets d JOIN core.projects p ON p.id = d.project_id WHERE 1=1"
                args = []
                idx = 1
                if workspace_ids is not None:
                    query += f" AND p.workspace_id = ANY(${idx}::uuid[])"
                    args.append(workspace_ids)
                    idx += 1
                if project_id:
                    query += f" AND d.project_id = ${idx}"
                    args.append(project_id)
                query += " ORDER BY d.created_at DESC;"
                rows = await conn.fetch(query, *args)
                return [dict(r) for r in rows]

        if project_id:
            return [d for d in _MEM_DATASETS.values() if d.get("project_id") == str(project_id)]
        return list(_MEM_DATASETS.values())

    async def get_dataset(self, dataset_id: str) -> Optional[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM datasets.datasets WHERE id = $1;", UUID(dataset_id))
                return dict(row) if row else None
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
                        exp_traj = case.get("expected_trajectory")
                        constraints = case.get("constraints") or {}
                        meta = case.get("metadata") or {}
                        labels = case.get("labels") or {}
                        annotator_meta = case.get("annotator_metadata") or {}

                        await conn.execute("""
                            INSERT INTO datasets.dataset_cases (
                                id, dataset_version_id, case_key, input, expected_output,
                                expected_trajectory, constraints, metadata, labels, annotator_metadata
                            ) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8::jsonb, $9::jsonb, $10::jsonb);
                        """, case_id, version_id, case["case_key"], case["input"],
                        case.get("expected_output"), exp_traj, constraints, meta, labels, annotator_meta)

                    return dict(row)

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

    async def list_dataset_versions(self, dataset_id: str) -> List[Dict[str, Any]]:
        """Lists immutable versions for a dataset."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT v.*,
                           (SELECT count(*) FROM datasets.dataset_cases c WHERE c.dataset_version_id = v.id) AS case_count
                    FROM datasets.dataset_versions v
                    WHERE v.dataset_id = $1
                    ORDER BY v.version DESC;
                """, UUID(dataset_id))
                return [dict(r) for r in rows]
        return sorted(
            [v for v in _MEM_DATASET_VERSIONS.values() if str(v.get("dataset_id")) == str(dataset_id)],
            key=lambda v: v.get("version", 0),
            reverse=True,
        )

    async def get_version_cases(self, version_id: str) -> List[Dict[str, Any]]:
        """Lists cases for a dataset version."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT * FROM datasets.dataset_cases
                    WHERE dataset_version_id = $1
                    ORDER BY case_key ASC;
                """, UUID(version_id))
                return [dict(r) for r in rows]

        return _MEM_DATASET_CASES.get(version_id, [])

    async def update_case_labels(
        self,
        version_id: str,
        case_id: str,
        labels: Dict[str, Any],
        annotator_metadata: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Updates human ground-truth labels and annotator metadata on a dataset case."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    UPDATE datasets.dataset_cases
                    SET labels = $1::jsonb, annotator_metadata = $2::jsonb
                    WHERE id = $3 AND dataset_version_id = $4
                    RETURNING *;
                """, labels, annotator_metadata, UUID(case_id), UUID(version_id))
                return dict(row) if row else None

        for case in _MEM_DATASET_CASES.get(version_id, []):
            if str(case.get("id")) == str(case_id):
                case["labels"] = labels
                case["annotator_metadata"] = annotator_metadata
                return case
        return None


dataset_service = DatasetService()
