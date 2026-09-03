# Test runner image: the full Python workspace plus the test tooling.
# Used by `make test-integration` and by CI so the live suite runs inside the
# compose network, where the API container can reach its webhook listener.
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .
COPY packages/ packages/
COPY apps/ apps/

RUN pip install --no-cache-dir -e ./packages/schemas \
    && pip install --no-cache-dir -e ./packages/trajectory \
    && pip install --no-cache-dir -e ./packages/evaluator-sdk \
    && pip install --no-cache-dir -e ./packages/regression \
    && pip install --no-cache-dir -e ./apps/api \
    && pip install --no-cache-dir -e ./apps/worker \
    && pip install --no-cache-dir -e ./apps/reference-agent \
    && pip install --no-cache-dir pytest pytest-asyncio pyyaml ruff

WORKDIR /src
CMD ["python", "-m", "pytest", "-q"]
