"""Public tests: python test_public.py

They show how to drive the simulator. They are not exhaustive.
"""
import sys

from simfs import run_schedule

CASES = {
    "one attempt": ([["k7@1"]], ""),
    "a corrected version": ([["k7@1"], ["c2@2"]], ""),
    "an old version runs last": ([["k7@2"], ["c2@1"]], ""),
    "two versions alternating": ([["k7@1", "c2@2"]], "k7@1 c2@2 " * 4),
    "killed after three steps, then requeued": ([["k7@1"], ["c2@1"]], "k7@1*3 k7@1#"),
    "a reader during an attempt": ([["k7@1", "reader"]], "k7@1*4 reader k7@1*4"),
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
