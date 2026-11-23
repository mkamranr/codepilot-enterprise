"""PostgreSQL-backed LangGraph checkpoints: every node's output is persisted, so a task survives worker
restarts and can wait for approvals indefinitely."""

from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

_setup_done: set[str] = set()


def thread_id_for(task_id: str) -> str:
    return f"engineering-task-{task_id}"


def config_for(task_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id_for(task_id)}, "recursion_limit": 250}


@asynccontextmanager
async def open_checkpointer(psycopg_url: str):
    async with AsyncPostgresSaver.from_conn_string(psycopg_url) as saver:
        if psycopg_url not in _setup_done:
            await saver.setup()  # idempotent; creates/migrates checkpoint tables
            _setup_done.add(psycopg_url)
        yield saver
