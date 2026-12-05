import asyncio
import os
import statistics
import time
from typing import Dict, List

import httpx


async def main() -> None:
    api_base = os.environ.get("TRAJECT_API_URL", "http://localhost:8000").rstrip("/")
    api_key = os.environ.get("TRAJECT_API_KEY", "traject_dev_engineer_key")
    iterations = int(os.environ.get("PROFILE_ITERATIONS", "30"))

    async with httpx.AsyncClient(
        base_url=api_base,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        projects = (await client.get("/api/v1/projects")).raise_for_status().json().get("projects", [])
        project_id = projects[0]["id"] if projects else "00000000-0000-0000-0000-000000000001"
        completed = []
        for proj in reversed(projects):
            runs = (await client.get(f"/api/v1/evaluation-runs?project_id={proj['id']}")).raise_for_status().json().get("runs", [])
            cand_completed = [r for r in runs if r.get("status") == "COMPLETED"]
            if len(cand_completed) >= 2:
                project_id = proj["id"]
                completed = cand_completed
                break

        endpoints = [
            ("GET /api/v1/projects", "GET", "/api/v1/projects", None),
            ("GET /api/v1/traces", "GET", f"/api/v1/traces?project_id={project_id}", None),
            ("GET /api/v1/sessions", "GET", f"/api/v1/sessions?project_id={project_id}", None),
            ("GET /api/v1/evaluation-runs", "GET", f"/api/v1/evaluation-runs?project_id={project_id}", None),
            ("GET /api/v1/regressions", "GET", f"/api/v1/regressions?project_id={project_id}", None),
            ("GET /api/v1/score-history", "GET", f"/api/v1/score-history?project_id={project_id}", None),
            ("GET /api/v1/alerts", "GET", f"/api/v1/alerts?project_id={project_id}", None),
            ("GET /api/v1/evaluators", "GET", f"/api/v1/evaluators?project_id={project_id}", None),
        ]
        if len(completed) >= 2:
            endpoints.append((
                "POST /api/v1/comparisons",
                "POST",
                "/api/v1/comparisons",
                {"baseline_run_id": completed[-1]["id"], "candidate_run_id": completed[0]["id"]},
            ))

        results: Dict[str, List[float]] = {name: [] for name, *_ in endpoints}
        for name, method, path, body in endpoints:
            for _ in range(iterations):
                t0 = time.perf_counter()
                if method == "POST":
                    resp = await client.post(path, json=body)
                else:
                    resp = await client.get(path)
                resp.raise_for_status()
                results[name].append((time.perf_counter() - t0) * 1000.0)

        print(f"Endpoint Latency Profile ({iterations} iterations each):")
        for name, samples in results.items():
            s = sorted(samples)
            p50 = statistics.median(s)
            p95 = s[min(len(s) - 1, int(0.95 * len(s)))]
            print(f"  {name:30s} p50={p50:6.2f} ms  p95={p95:6.2f} ms  max={max(s):6.2f} ms")


if __name__ == "__main__":
    asyncio.run(main())
