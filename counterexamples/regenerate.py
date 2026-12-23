"""Grade deliberately incorrect solutions and write their counterexample traces.

    python counterexamples/regenerate.py            rewrite the .txt files
    python counterexamples/regenerate.py --check    fail if any trace differs
"""
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
# trace file: (grader module, solution, failure kind)
CASES = {
    "level1_lost_reply": ("grader.grade", "solutions/wrong/w2_trust_link_error.py", "atomic"),
    "level1_lock_and_exit": ("grader.grade", "solutions/wrong/w4_lock_and_exit.py", "truthful"),
    "level2_aba": ("level2.grade", "level2/solutions/wrong/w1_no_recheck.py", "identity"),
    "level2_rollback": ("level2.grade", "level2/solutions/wrong/w2_rename_over.py", "rollback"),
    "level2_premature_cleanup": ("level2.grade", "level2/solutions/wrong/w3_clean_all_staging.py",
                                 "progress"),
}


def trace(case):
    module, solution, kind = case
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "result.json"
        subprocess.run([sys.executable, "-m", module, solution, "--json", str(out)],
                       cwd=REPO, stdout=subprocess.DEVNULL)      # exits 1 because grading fails
        result = json.loads(out.read_text(encoding="utf-8"))
    failure = result["failures"][kind]
    return "\n".join([f"Deliberately incorrect solution: {solution}",
                      f"Reproduce: python -m {module} {solution}",
                      f"Scenario: {failure['scenario']}   Reward: {result['reward']}", "",
                      *failure["trace"], f"  => {failure['message']}", ""])


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        texts = dict(zip(CASES, pool.map(trace, CASES.values())))
    bad = []
    for name, text in texts.items():
        path = HERE / f"{name}.txt"
        if "--check" not in sys.argv:
            path.write_text(text, encoding="utf-8", newline="\n")
        elif path.read_text(encoding="utf-8") != text:
            bad.append(name)
    print(f"differs: {bad}" if bad else f"{len(texts)} traces ok")
    sys.exit(bool(bad))
