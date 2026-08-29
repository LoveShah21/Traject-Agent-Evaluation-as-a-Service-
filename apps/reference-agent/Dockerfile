FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY apps/reference-agent/ apps/reference-agent/

RUN pip install --no-cache-dir -e ./apps/reference-agent

CMD ["python", "-m", "reference_agent.agent"]
