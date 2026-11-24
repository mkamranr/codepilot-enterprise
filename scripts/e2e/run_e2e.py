"""Build the UI, start the E2E stack, run the browser suite, stop the stack. Exit code = suite result.

    cd backend && uv run python ../scripts/e2e/run_e2e.py [--skip-build] [--headed]

Needs Node (frontend dependencies installed) and Google Chrome (set CHROME_PATH if it is not in the default place).
Screenshots: .tmp/e2e/. Stack log: .tmp/e2e/stack.log.
"""

import argparse
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
OUT = ROOT / ".tmp" / "e2e"


def wait_ready(url: str, proc: subprocess.Popen, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"E2E stack exited with {proc.returncode}; see {OUT / 'stack.log'}")
        try:
            with urllib.request.urlopen(url, timeout=2) as r:  # noqa: S310 - fixed local http URL
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1)
    raise SystemExit(f"E2E stack not ready after {timeout}s; see {OUT / 'stack.log'}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--fake-port", type=int, default=18081)
    args = ap.parse_args()
    npm, node = shutil.which("npm"), shutil.which("node")
    if not (npm and node):
        raise SystemExit("node/npm not found")
    OUT.mkdir(parents=True, exist_ok=True)
    if not args.skip_build:
        subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)

    log = (OUT / "stack.log").open("w", encoding="utf-8")
    stack = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "e2e" / "stack.py"), "--port", str(args.port),
                              "--fake-port", str(args.fake_port)], cwd=ROOT / "backend", stdout=log,
                             stderr=subprocess.STDOUT)
    try:
        wait_ready(f"http://127.0.0.1:{args.port}/health/ready", stack)
        cmd = [node, "e2e/run.mjs", "--base", f"http://127.0.0.1:{args.port}",
               "--fakes", f"http://127.0.0.1:{args.fake_port}", "--out", str(OUT)]
        if args.headed:
            cmd.append("--headed")
        return subprocess.run(cmd, cwd=FRONTEND).returncode
    finally:
        stack.terminate()
        try:
            stack.wait(timeout=15)
        except subprocess.TimeoutExpired:
            stack.kill()
        log.close()


if __name__ == "__main__":
    sys.exit(main())
