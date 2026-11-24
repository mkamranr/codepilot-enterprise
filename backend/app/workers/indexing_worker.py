"""Repository indexing worker (queue ``indexing``). Downloads with the requesting user's token, never executes
repository code - parsing is Tree-sitter only."""

import logging

from app.core.logging import configure_logging
from app.modules.repository_intelligence.indexer import RepositoryIndexer
from app.workers.celery_app import celery_app
from app.workers.runtime import run_job

log = logging.getLogger(__name__)
configure_logging()


@celery_app.task(name="indexing.run", acks_late=True)
def run_repository_index(index_id: str) -> str:
    outcome = run_job(lambda sf: RepositoryIndexer(sf).run(index_id))
    log.info("Index job finished", extra={"index_id": index_id, "outcome": outcome})
    return outcome
