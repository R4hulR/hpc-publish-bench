"""Create isolated Level 2 run folders.   python -m level2.make_eval F:/RL-eval-l2 2"""
import sys
from pathlib import Path

import make_eval as base

TASK = Path(__file__).resolve().parent / "task"
FILES = {f: TASK / f for f in ("PROMPT.md", "simfs.py", "solution.py", "test_public.py")}
STARTER = base.STARTER.replace("root, attempt_id", "root, version, attempt_id")


def build(out, count):
    if FILES["solution.py"].read_text(encoding="utf-8") != STARTER:
        sys.exit("level2/task/solution.py is not the starter file; restore it first")
    base.TASKS = {"run": FILES}
    return base.build(out, {"run": count})


if __name__ == "__main__":
    for path in build(sys.argv[1], int(sys.argv[2])):
        print(path)
