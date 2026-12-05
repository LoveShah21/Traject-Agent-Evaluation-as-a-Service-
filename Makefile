.PHONY: help up down restart logs test test-unit test-integration lint build clean benchmark

COMPOSE_PROJECT ?= traject-agent-evaluation-as-a-service-
COMPOSE_NETWORK ?= $(COMPOSE_PROJECT)_default
TEST_IMAGE      ?= traject-tests:local

help:
	@echo "Traject Developer Commands"
	@echo "--------------------------"
	@echo "make up               - Start all services with Docker Compose"
	@echo "make down             - Stop all services and keep volumes"
	@echo "make clean            - Stop all services and remove volumes"
	@echo "make logs             - View logs from all services"
	@echo "make test             - Run unit tests, then integration tests"
	@echo "make test-unit        - Run the offline unit suite only"
	@echo "make test-integration - Run the live-stack suite (requires 'make up')"
	@echo "make lint             - Run ruff linter"
	@echo "make build            - Build all Docker images"
	@echo "make benchmark        - Run perturbation benchmark and write docs/BENCHMARK_REPORT.md"

up:
	docker compose up -d --build

down:
	docker compose down

clean:
	docker compose down -v

logs:
	docker compose logs -f

test: test-unit test-integration

test-unit:
	pytest tests/ -v

# The live suite runs inside the compose network so the API container can reach
# the test process's webhook listener by hostname.
test-integration: build-test-image
	docker run --rm \
	  --name traject-integration-tests \
	  --hostname traject-integration-tests \
	  --network $(COMPOSE_NETWORK) \
	  -v "$(CURDIR):/src" -w /src \
	  -e TRAJECT_API_URL=http://api:8000 \
	  -e TRAJECT_POSTGRES_DSN=postgresql://traject:traject_secret@postgres:5432/traject \
	  -e TRAJECT_CLICKHOUSE_URL=http://clickhouse:8123 \
	  -e TRAJECT_REDIS_HOST=redis \
	  -e TRAJECT_OTLP_ENDPOINT=http://otel-collector:4318/v1/traces \
	  -e TRAJECT_COLLECTOR_HEALTH_URL=http://otel-collector:13133/ \
	  -e TRAJECT_WEBHOOK_HOST=traject-integration-tests \
	  $(TEST_IMAGE) \
	  python -m pytest tests/integration/test_live_stack.py -m integration -v

build-test-image:
	docker build -f infra/test/Dockerfile -t $(TEST_IMAGE) .

lint:
	ruff check .

build:
	docker compose build

benchmark:
	python benchmarks/run_benchmark.py --live-stack
