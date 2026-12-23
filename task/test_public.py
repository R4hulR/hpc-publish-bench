"""Public tests: python test_public.py

They show how to drive the simulator. They are not exhaustive.
"""
import sys

from simfs import run_schedule

CASES = {
    "one attempt": ([["k7"]], ""),
    "one attempt after another": ([["k7"], ["c2"]], ""),
    "two attempts alternating": ([["k7", "c2"]], "k7 c2 " * 4),
    "killed after three steps, then requeued": ([["k7"], ["c2"]], "k7*3 k7#"),
    "a reader during an attempt": ([["k7", "reader"]], "k7*4 reader k7*4"),
}

if __name__ == "__main__":
    failed = 0
    for name, (groups, schedule) in CASES.items():
        report = run_schedule("solution.py", groups, schedule)
        print("PASS" if report.ok else "FAIL", name)
        if not report.ok:
            failed += 1
            print(report, "\n")
    sys.exit(bool(failed))
