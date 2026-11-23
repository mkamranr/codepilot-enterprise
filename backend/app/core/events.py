"""Event notification bus (Redis pub/sub).

PostgreSQL ``task_events`` is the source of truth; Redis only delivers *wake-up* notifications so SSE
streams can fetch new rows immediately. If Redis is unavailable, streams fall back to polling.
"""

import json
import logging
from typing import Any

from redis import asyncio as aioredis

log = logging.getLogger(__name__)

TASK_CHANNEL = "codepilot:task:{task_id}"
ORG_CHANNEL = "codepilot:org:{org_id}"


class EventBus:
    def __init__(self, redis: aioredis.Redis | None) -> None:
        self.redis = redis

    async def publish(self, channel: str, payload: dict[str, Any]) -> None:
        if self.redis is None:
            return
        try:
            await self.redis.publish(channel, json.dumps(payload, default=str))
        except Exception as exc:  # delivery is best-effort; persistence already happened
            log.warning("Event publish failed: %s", type(exc).__name__)

    async def notify_task(self, org_id: Any, task_id: Any, sequence: int, event_type: str) -> None:
        payload = {"task_id": str(task_id), "sequence": sequence, "event": event_type}
        await self.publish(TASK_CHANNEL.format(task_id=task_id), payload)
        await self.publish(ORG_CHANNEL.format(org_id=org_id), payload)


def create_redis(url: str) -> aioredis.Redis:
    return aioredis.from_url(url, decode_responses=True, socket_connect_timeout=2, health_check_interval=30)
