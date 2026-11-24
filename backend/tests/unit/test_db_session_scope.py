"""The request session must commit before the response is sent.

FastAPI's default scope for ``yield`` dependencies ends them *after* the response, so a plain
``Depends(get_db_session)`` commits too late: a browser following a redirect (OAuth callback after login start)
or opening a task right after creating it could read data that is not committed yet. Found by the E2E suite.
"""

import re
from pathlib import Path

from app.database.session import DB_SESSION, get_db_session

APP = Path(__file__).resolve().parents[2] / "app"


def test_shared_dependency_commits_before_response():
    assert DB_SESSION.dependency is get_db_session
    assert DB_SESSION.scope == "function"


def test_no_request_scoped_session_dependencies():
    offenders = []
    for path in APP.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"Depends\(\s*get_db_session\s*(,[^)]*)?\)", text):
            if path.name != "session.py" and 'scope="function"' not in (m.group(1) or ""):
                offenders.append(f"{path.relative_to(APP)}: {m.group(0)}")
    assert not offenders, "use DB_SESSION instead of Depends(get_db_session): " + "; ".join(offenders)
