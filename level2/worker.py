"""Level 1's solution worker, running Level 2's simulator."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "task"), str(HERE.parent)]
import simfs  # noqa: E402,F401  must be loaded first, so the shared modules use this one
from grader import worker as base  # noqa: E402


class WorkerProgram(base.WorkerProgram):
    def __init__(self, source, nfiles):
        self.queries = 0
        env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH")}
        self.proc = subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).resolve())], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._send({"source": source, "nfiles": nfiles})


if __name__ == "__main__":
    base.main()
