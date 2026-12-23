"""Runs untrusted solution code in its own process.

The worker only ever learns the call results one attempt has already received. It never
sees the schedule, the other attempts or the grader's state, and it cannot write the
verdict. This is process separation, not an operating-system sandbox.
"""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

TASK = Path(__file__).resolve().parent.parent / "task"
sys.path.insert(0, str(TASK))
from simfs import Violation, replay  # noqa: E402

QUERY_TIMEOUT = 10.0


def _enc(x):
    if isinstance(x, (bytes, bytearray)):
        return {"b": bytes(x).decode("latin-1")}
    if isinstance(x, (tuple, list)):
        return [_enc(v) for v in x]
    if isinstance(x, dict):
        return {"d": [[_enc(k), _enc(v)] for k, v in x.items()]}
    if x is None or isinstance(x, (str, int, bool)):
        return x
    return {"r": f"<{type(x).__name__}>"}      # any other type can only be a wrong answer


def _dec(x):
    if isinstance(x, list):
        return [_dec(v) for v in x]
    if isinstance(x, dict):
        if "b" in x:
            return x["b"].encode("latin-1")
        if "d" in x:
            try:
                return {_dec(k): _dec(v) for k, v in x["d"]}
            except TypeError:
                return x
        return x["r"]
    return x


class WorkerProgram:
    """Same interface as simfs.LocalProgram, backed by a separate process."""

    def __init__(self, source, nfiles):
        self.queries = 0
        env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH")}
        self.proc = subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).resolve())], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._send({"source": source, "nfiles": nfiles})

    def _send(self, msg):
        try:
            self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
            self.proc.stdin.flush()
        except OSError:
            pass    # the read that follows reports the dead worker

    def next(self, attempt, results):
        self.queries += 1
        timed_out = []
        watchdog = threading.Timer(QUERY_TIMEOUT, lambda: (timed_out.append(1), self.proc.kill()))
        watchdog.start()
        try:
            self._send([attempt, _enc(results)])
            line = self.proc.stdout.readline()
        finally:
            watchdog.cancel()
        if not line:
            raise Violation("contract", "solution hung without making a filesystem call"
                            if timed_out else "solution terminated its process")
        kind, payload, digest = json.loads(line)
        payload = _dec(payload)
        return kind, tuple(payload) if kind == "call" else payload, bytes.fromhex(digest)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        for pipe in (self.proc.stdin, self.proc.stdout):
            try:
                pipe.close()
            except OSError:
                pass    # closing flushes, which fails if the solution killed the worker


def main():
    channel = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)                       # anything the solution prints is discarded
    sys.stdout = sys.stderr
    requests = sys.stdin.buffer
    sys.stdin = None
    setup = json.loads(requests.readline())
    code = compile(setup["source"], "solution.py", "exec")
    for line in requests:
        attempt, results = json.loads(line)
        results = [tuple(r) for r in _dec(results)]
        kind, payload, digest = replay(code, attempt, setup["nfiles"], results)
        channel.write(json.dumps([kind, _enc(payload), digest.hex()]).encode() + b"\n")
        channel.flush()


if __name__ == "__main__":
    main()
