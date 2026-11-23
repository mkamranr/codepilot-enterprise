"""Rate limiting (slowapi). In-memory by default; Redis-backed when RATE_LIMIT_STORAGE is set."""

import os

from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=os.environ.get("RATE_LIMIT_STORAGE", "memory://"),
    default_limits=[],
    enabled=os.environ.get("RATE_LIMIT_ENABLED", "true").lower() == "true",
)
