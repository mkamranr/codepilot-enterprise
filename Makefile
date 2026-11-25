# Linux/macOS developer and deployment shortcuts. On Windows use scripts/dev.ps1.
.PHONY: init check test backend-test frontend-test contract images sandbox-images save-images offline-bundle \
        preflight up down logs \
        monitoring alerts-reload alerts-test backup restore restore-verify release dashboards e2e eval eval-validate \
        eval-selftest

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

save-images: ## every image the deployment needs in one tar (the offline bundle includes them too)
	scripts/offline/images.sh --external | xargs -n1 docker pull --quiet
	docker save -o codepilot-images-$(VERSION).tar $$(scripts/offline/images.sh)

offline-bundle: ## air-gapped installation bundle in dist/ (docs/OFFLINE_INSTALL.md); ARGS=--no-build|--allow-dirty
	scripts/offline/build-bundle.sh $(ARGS)
preflight: ## check .env, images, compose configuration and host before starting
	scripts/offline/preflight.sh

up:
	docker compose up -d
down:
	docker compose down
logs:
	docker compose logs -f backend worker sandbox-worker
monitoring: ## start Prometheus, Alertmanager + Grafana as well
	docker compose --profile monitoring up -d
alerts-reload: ## apply changed ALERT_* settings from .env
	docker compose --profile monitoring up -d --force-recreate alertmanager-config alertmanager
alerts-test: ## send a test alert through every configured channel (resolves after 5 minutes)
	docker compose exec alertmanager amtool alert add CodePilotTestAlert severity=warning \
	  --annotation=summary="Test alert from make alerts-test" \
	  --annotation=description="Alert delivery works. It resolves by itself in about 5 minutes." \
	  --alertmanager.url=http://127.0.0.1:9093
	@echo "Sent. Expect it in CodePilot (bell icon) and your ALERT_* channels within about a minute."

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
