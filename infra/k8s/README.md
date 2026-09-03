# Traject on Kubernetes

Manifests for the production topology in `SYSTEM_DESIGN.md` §3: separate
deployments for the API, the worker/normalizer, the OTel Collector and the
dashboard, with the data stores addressed as **external** services.

## What is in-cluster

| Manifest | Resources |
|---|---|
| `00-namespace.yaml` | `traject` namespace |
| `10-config.yaml` | `traject-config` ConfigMap — non-secret settings and the endpoints of the external data stores |
| `11-secret.yaml` | `traject-secrets` Secret — **placeholders only**, see below |
| `20-api.yaml` | API Deployment (2 replicas) + ClusterIP Service |
| `21-worker.yaml` | Worker Deployment (2 replicas) |
| `22-otel-collector.yaml` | Collector ConfigMap + Deployment + Service (OTLP gRPC 4317, HTTP 4318) |
| `23-web.yaml` | Dashboard Deployment + Service |
| `30-ingress.yaml` | Ingress routing `/api` and `/health` to the API and `/` to the dashboard |

## What is *not* in-cluster

`SYSTEM_DESIGN.md` §3 calls for "managed PostgreSQL/ClickHouse/object storage
where available", so these are **external dependencies** this chart does not
deploy:

- **PostgreSQL** — control plane source of truth. Provision it, run every file in
  `infra/postgres/migrations/` in numeric order, then set `POSTGRES_HOST` /
  `POSTGRES_PORT` / `POSTGRES_DB` in the ConfigMap and the credentials in the Secret.
- **ClickHouse** — span store. Apply `infra/clickhouse/init.sql`, then set
  `CLICKHOUSE_HOST` / `CLICKHOUSE_PORT` / `CLICKHOUSE_DB`.
- **Redis** — trace stream. Set `REDIS_HOST` / `REDIS_PORT`.
- **Object storage** — S3-compatible, holds evaluation report artifacts under
  `reports/run_<id>/`. Set `OBJECT_STORAGE_ENDPOINT` / `OBJECT_STORAGE_BUCKET`
  and the access keys.

The default ConfigMap values point at a `traject-data` namespace as a
placeholder; replace them with your managed endpoints.

## Before you apply

1. **Replace every `REPLACE_ME` in `11-secret.yaml`.** The file is committed as a
   shape reference. Use a SealedSecret, External Secrets Operator reference, or a
   CSI secret volume — `SYSTEM_DESIGN.md` §15 requires credentials to live in a
   secret manager.
2. **Rotate the seeded development API keys.** Migration
   `007_phase5_api_keys_rbac.sql` seeds four known keys for local development.
   Delete or rotate them before exposing the platform.
3. **Publish the images.** The manifests reference `ghcr.io/traject/{api,worker,web}:latest`.
   Build them from `apps/*/Dockerfile` and push to your registry, or edit the
   `image:` fields. `NEXT_PUBLIC_*` values are inlined into the web image at
   build time, so the dashboard image is environment-specific
   (see `docs/DECISIONS.md`, Decision 006).
4. **Set a real host in `30-ingress.yaml`** and confirm your ingress class.

## Validate

```bash
# Offline schema validation, no cluster required:
docker run --rm -v "$PWD/infra/k8s:/manifests" ghcr.io/yannh/kubeconform:latest \
  -strict -summary /manifests

# Against a cluster:
kubectl apply --dry-run=client -f infra/k8s/ --recursive
kubectl apply --dry-run=server -f infra/k8s/ --recursive   # needs the namespace to exist
```

## Probes

The API's readiness probe hits `/health/ready`, which verifies Postgres,
ClickHouse, Redis and object storage connectivity — so a pod only receives
traffic once its dependencies are actually reachable. `/health` is liveness only.
The collector image is distroless, so its probes are `httpGet` against the
`health_check` extension on port 13133.
