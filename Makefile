# Linux/macOS developer and deployment shortcuts. On Windows use scripts/dev.ps1.
.PHONY: init check test backend-test frontend-test contract images sandbox-images save-images up down logs \
        monitoring backup restore restore-verify release dashboards e2e eval eval-validate eval-selftest

VERSION ?= $(shell cat VERSION)
PREFIX  ?= codepilot

init:
	cd backend && uv sync
	cd frontend && npm ci

check: ## lint, typecheck, tests, API contract and air-gap checks
	cd backend && uv run ruff check . ../scripts ../evaluation && uv run pytest -q && uv run python ../scripts/development/check_api_paths.py
	cd frontend && npm run typecheck && npm run lint && npm test && npm run build && npm run check:airgap

test: backend-test frontend-test
backend-test:
	cd backend && uv run pytest -q
frontend-test:
	cd frontend && npm test

e2e: ## browser end-to-end suite: built UI + real backend, fake GitLab/LLM, local Chrome (CHROME_PATH)
	cd backend && uv run python ../scripts/e2e/run_e2e.py

# AI evaluation (evaluation/README.md): make eval LLM_URL=http://vllm:8000/v1 MODEL=qwen2.5-coder-32b-instruct
eval:
	@test -n "$(LLM_URL)" -a -n "$(MODEL)" || (echo "usage: make eval LLM_URL=... MODEL=... [ARGS=...]"; exit 2)
	cd backend && uv run python ../evaluation/run_eval.py --llm-url $(LLM_URL) --model $(MODEL) $(ARGS)
eval-validate:
	cd backend && uv run python ../evaluation/run_eval.py --validate
eval-selftest:
	cd backend && uv run python ../evaluation/run_eval.py --self-test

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
monitoring: ## start Prometheus + Grafana as well
	docker compose --profile monitoring up -d

# Backups: BACKUP_DIR=/var/backups/codepilot KEEP=14 make backup ; make restore FROM=/var/backups/codepilot/codepilot-...
BACKUP_DIR ?= /var/backups/codepilot
KEEP ?= 14
backup:
	scripts/ops/backup.sh --dir $(BACKUP_DIR) --keep $(KEEP)
restore:
	@test -n "$(FROM)" || (echo "usage: make restore FROM=<backup dir>"; exit 2)
	scripts/ops/restore.sh $(FROM)
restore-verify:
	@test -n "$(FROM)" || (echo "usage: make restore-verify FROM=<backup dir>"; exit 2)
	scripts/ops/restore.sh $(FROM) --verify

release: ## source tarball + checksums in dist/ (add ARGS=--images to include the images)
	scripts/ops/release.sh $(ARGS)

dashboards: ## regenerate the Grafana dashboards from scripts/ops/build_dashboards.py
	python3 scripts/ops/build_dashboards.py
