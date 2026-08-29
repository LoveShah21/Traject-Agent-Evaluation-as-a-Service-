.PHONY: help up down restart logs test lint build clean

help:
	@echo "Traject Developer Commands"
	@echo "--------------------------"
	@echo "make up        - Start all services with Docker Compose"
	@echo "make down      - Stop all services and keep volumes"
	@echo "make clean     - Stop all services and remove volumes"
	@echo "make logs      - View logs from all services"
	@echo "make test      - Run all unit and integration tests"
	@echo "make lint      - Run ruff linter"
	@echo "make build     - Build all Docker images"

up:
	docker compose up -d

down:
	docker compose down

clean:
	docker compose down -v

logs:
	docker compose logs -f

test:
	pytest tests/ -v

lint:
	ruff check .

build:
	docker compose build
