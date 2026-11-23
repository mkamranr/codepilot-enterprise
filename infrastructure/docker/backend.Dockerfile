# Backend image: API, workflow worker, scheduler and sandbox worker (same code, different commands).
FROM ghcr.io/astral-sh/uv:0.5.11 AS uv

FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN rm -rf tests .pytest-pg .venv

FROM python:3.12-slim
# git: the workflow worker clones and pushes repositories (token injected via env-scoped git config, never argv).
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 codepilot && useradd -u 1000 -g 1000 -m -s /usr/sbin/nologin codepilot \
    && mkdir -p /data/repositories /data/execution && chown -R codepilot:codepilot /data
COPY --from=build /opt/venv /opt/venv
COPY --from=build --chown=codepilot:codepilot /app /app
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 GIT_TERMINAL_PROMPT=0
WORKDIR /app
USER codepilot
EXPOSE 8000
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
