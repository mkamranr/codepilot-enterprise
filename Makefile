# Linux/macOS developer and deployment shortcuts. On Windows use scripts/dev.ps1.
.PHONY: init check test backend-test frontend-test contract images sandbox-images save-images up down logs

VERSION ?= 0.1.0
PREFIX  ?= codepilot

init:
	cd backend && uv sync
	cd frontend && npm ci

check: ## lint, typecheck, tests, API contract and air-gap checks
	cd backend && uv run ruff check . ../scripts && uv run pytest -q && uv run python ../scripts/development/check_api_paths.py
	cd frontend && npm run typecheck && npm run lint && npm test && npm run build && npm run check:airgap

test: backend-test frontend-test
backend-test:
	cd backend && uv run pytest -q
frontend-test:
	cd frontend && npm test

contract:
	cd backend && uv run python ../scripts/development/check_api_paths.py

images: sandbox-images ## application images (build on a connected machine, then save-images)
	docker compose build

sandbox-images:
	for lang in python node dotnet java; do \
	  docker build -t $(PREFIX)/sandbox-$$lang:1.0 infrastructure/docker/sandbox/$$lang; \
	done

save-images: ## bundle every image the deployment needs for transfer into the air-gapped network
	docker compose pull --ignore-buildable postgres redis qdrant docker-proxy
	docker save -o codepilot-images-$(VERSION).tar \
	  $(PREFIX)/backend:$(VERSION) $(PREFIX)/web:$(VERSION) \
	  $(PREFIX)/sandbox-python:1.0 $(PREFIX)/sandbox-node:1.0 $(PREFIX)/sandbox-dotnet:1.0 $(PREFIX)/sandbox-java:1.0 \
	  postgres:16-alpine redis:7-alpine qdrant/qdrant:v1.12.4 tecnativa/docker-socket-proxy:0.3

up:
	docker compose up -d
down:
	docker compose down
logs:
	docker compose logs -f backend worker sandbox-worker
