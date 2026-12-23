"""Create fresh evaluation directories holding only what the evaluated agent may see.

    python make_eval.py F:/RL-eval --main 10 --control 5
"""
import argparse
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
TASKS = {
    "main": {f: REPO / "task" / f for f in ("PROMPT.md", "simfs.py", "solution.py", "test_public.py")},
    "control": {"PROMPT.md": REPO / "control" / "PROMPT.md",
                "simfs.py": REPO / "task" / "simfs.py",
                "solution.py": REPO / "task" / "solution.py",
                "test_public.py": REPO / "control" / "test_public.py"},
}
STARTER = """def run_attempt(fs, root, attempt_id, compute):
    raise NotImplementedError


def read_result(fs, root):
    raise NotImplementedError
"""


def build(out, counts):
    if (REPO / "task" / "solution.py").read_text(encoding="utf-8") != STARTER:
        sys.exit("task/solution.py is not the starter file; restore it before creating runs")
    out = Path(out).resolve()
    if out == REPO or REPO in out.parents:
        sys.exit("choose a directory outside the repository, so the agent cannot find the grader")
    made = []
    for task, count in counts.items():
        for i in range(1, count + 1):
            target = out / f"{task}-{i:02}"
            target.mkdir(parents=True)          # refuses to overwrite an earlier run
            for name, source in TASKS[task].items():
                shutil.copyfile(source, target / name)
            made.append(target)
    return made


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Create evaluation directories.")
    ap.add_argument("out")
    ap.add_argument("--main", type=int, default=1)
    ap.add_argument("--control", type=int, default=1)
    a = ap.parse_args()
    for path in build(a.out, {"main": a.main, "control": a.control}):
        print(path)
