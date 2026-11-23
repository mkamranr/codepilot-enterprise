"""Local backing services without Docker: embedded PostgreSQL (pgserver) and an in-memory Redis (fakeredis TCP).

Development only. Data persists in .dev-pg/ between runs; Redis state is lost on exit.

    cd backend && uv run python ../scripts/development/dev_services.py

Writes DATABASE_URL / REDIS_URL to .dev-services.env at the repository root (pgserver picks a free port on each
start, so scripts/dev.ps1 and `make dev-*` read them from there), then keeps running until Ctrl+C.
Sandbox execution still needs Docker; without it, tasks fail at the testing stage with a clear error.
"""

import argparse
import sys
import threading
import time
from pathlib import Path

import pgserver
import psycopg
from fakeredis import TcpFakeServer

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--redis-port", type=int, default=6379)
    ap.add_argument("--database", default="codepilot")
    args = ap.parse_args()

    pg = pgserver.get_server(str(ROOT / ".dev-pg"), cleanup_mode="stop")
    base = pg.get_uri()
    with psycopg.connect(base, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (args.database,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{args.database}"')
    db_url = base.rsplit("/", 1)[0] + f"/{args.database}"

    redis = TcpFakeServer(("127.0.0.1", args.redis_port), server_type="redis")
    threading.Thread(target=redis.serve_forever, daemon=True).start()

    env = (f"DATABASE_URL={db_url.replace('postgresql://', 'postgresql+asyncpg://')}\n"
           f"REDIS_URL=redis://127.0.0.1:{args.redis_port}/0\n")
    env_file = ROOT / ".dev-services.env"
    env_file.write_text(env, encoding="utf-8")
    print(f"Backing services running (Ctrl+C to stop). Wrote {env_file}:\n\n{env}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        redis.shutdown()
        env_file.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
