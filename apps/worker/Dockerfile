FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy packages and app files
COPY pyproject.toml .
COPY packages/ packages/
COPY apps/api/ apps/api/
COPY apps/worker/ apps/worker/

# Install editable packages and dependencies
RUN pip install --no-cache-dir -e ./packages/schemas \
    && pip install --no-cache-dir -e ./packages/trajectory \
    && pip install --no-cache-dir -e ./packages/evaluator-sdk \
    && pip install --no-cache-dir -e ./packages/regression \
    && pip install --no-cache-dir -e ./apps/api \
    && pip install --no-cache-dir -e ./apps/worker

CMD ["python", "-m", "worker.main"]
