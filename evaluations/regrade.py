"""Regrade the recorded model submissions and compare with results.jsonl.

    python evaluations/regrade.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = {1: "grader.grade", 2: "level2.grade"}


def stable(result):
    """Everything except timings and memory."""
    return {**result, "scenarios": [{k: v for k, v in s.items() if k not in ("seconds", "peak_mb")}
                                    for s in result["scenarios"]]}


if __name__ == "__main__":
    same = True
    for line in (HERE / "results.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            subprocess.run([sys.executable, "-m", MODULES[record["level"]],
                            str(HERE / record["submission"]), "--json", str(out)],
                           cwd=HERE.parent, stdout=subprocess.DEVNULL)
            result = json.loads(out.read_text(encoding="utf-8"))
        ok = stable(result) == stable(record["result"])
        same &= ok
        print(f"level {record['level']}  {record['model']:16} reward {result['reward']}  "
              f"states {sum(s['states'] for s in result['scenarios']):7,}  "
              f"{'matches record' if ok else 'DIFFERS FROM RECORD'}")
    sys.exit(not same)
