"""Runs every check. Each one gets its own server and database, so they can run together.

python verify.py [--browser] [name ...]   Names such as safety or phone run only those checks.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SUITES = ["system", "planner", "language", "providers", "safety", "features", "groups", "report"]
JOBS = {f"test_{s}": ["-m", "unittest", "-v", f"test_{s}"] for s in SUITES}
JOBS["evaluate"] = ["evaluate.py"]
if "--browser" in sys.argv:
    JOBS["browser desktop"] = ["browser_test.py", "desktop"]
    JOBS["browser phone"] = ["browser_test.py", "phone"]
    JOBS["browser group"] = ["browser_test.py", "group"]
    JOBS["browser evaluation"] = ["browser_test.py", "evaluation"]
    # The acceptance tests of the interface start their own app, with a clock they can move.
    for n in range(4):
        JOBS[f"ux part {n + 1}"] = ["-m", "unittest", "-v", *(a for i in range(n + 1, 37, 4) for a in ("-k", f"test_{i:02}_")), "test_ux"]

if picked := [a for a in sys.argv[1:] if not a.startswith("-")]:
    JOBS = {k: v for k, v in JOBS.items() if any(p in k for p in picked)}


def clean():
    """The checks never use a real model, whatever this machine has configured."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("LLM_")
        and not k.endswith("_API_KEY")
        and k != "EVAL_REPORT"
    }
    return env | {"LLM_RPM": "0", "EVAL_ENABLED": "1", "PYTHONDONTWRITEBYTECODE": "1", "WEATHER": "0"}


def run(job):
    name, args = job
    with tempfile.TemporaryDirectory() as folder:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = clean() | {
            "TWIGGY_DB": str(Path(folder) / "test.db"),
            "BASE_URL": base,
            "MCP_URL": base + "/mcp",
        }
        with open(Path(folder) / "server.log", "w+", encoding="utf8") as log:
            server = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app:app", "--port", str(port)],
                env=env,
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(300):
                    try:
                        socket.create_connection(("127.0.0.1", port), 0.2).close()
                        break
                    except OSError:
                        time.sleep(0.1)
                done = subprocess.run(
                    [sys.executable, *args],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf8",
                    errors="replace",
                )
            finally:
                server.terminate()
                server.wait(timeout=10)
            log.seek(0)
            print(f"== {name}\n{done.stdout}", flush=True)
            return name, done.returncode, log.read()


with ThreadPoolExecutor(int(os.getenv("VERIFY_JOBS", "4"))) as pool:
    results = list(pool.map(run, JOBS.items()))
Path("verify.log").write_text(
    "\n".join(f"== {name}\n{log}" for name, _, log in results), encoding="utf8"
)
failed = [name for name, code, _ in results if code]
print(
    "FAILED: " + ", ".join(failed) if failed else f"All {len(results)} checks passed."
)
sys.exit(bool(failed))
