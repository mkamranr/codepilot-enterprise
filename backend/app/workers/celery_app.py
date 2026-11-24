"""Celery application shared by the workflow worker, the sandbox worker and beat.

Queues: ``workflows`` (LangGraph execution — no Docker access), ``sandbox`` (the only process allowed to
talk to the Docker API, via docker-socket-proxy), ``indexing`` (repository indexing), ``maintenance``
(recovery jobs, index auto-refresh).
"""

import asyncio
import sys

from celery import Celery

from app.config import get_settings

if sys.platform == "win32":  # psycopg async requires a selector loop on Windows
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

settings = get_settings()

celery_app = Celery("codepilot", broker=settings.redis_url, backend=settings.redis_url,
                    include=["app.workers.task_worker", "app.workers.sandbox_worker",
                             "app.workers.maintenance_worker", "app.workers.indexing_worker"])
celery_app.conf.update(
    task_acks_late=True,                 # a job is acknowledged only after it finished ...
    task_reject_on_worker_lost=True,     # ... so a crashed worker's job is redelivered
    worker_prefetch_multiplier=1,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    result_expires=3600,
    broker_transport_options={"visibility_timeout": 4 * 3600},
    task_routes={"workflows.*": {"queue": "workflows"}, "sandbox.*": {"queue": "sandbox"},
                 "indexing.*": {"queue": "indexing"},
                 "maintenance.*": {"queue": "maintenance"}},
    beat_schedule={"recover-stalled-tasks": {"task": "maintenance.recover_stalled", "schedule": 120.0},
                   "refresh-repository-indexes": {"task": "maintenance.refresh_indexes", "schedule": 300.0}},
    timezone="UTC",
)
