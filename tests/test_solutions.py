"""References and alternatives pass; each wrong solution fails for its intended reason."""
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from grader.grade import SCENARIOS, grade
from simfs import MAX_CALLS

SOL = Path(__file__).resolve().parent.parent / "solutions"
# solution: (requirement it must violate, easier conditions it must still pass)
WRONG = {
    "w1_check_then_rename": ("stable", {"serial, no faults", "kills only", "lost replies only"}),
    "w2_trust_link_error": ("atomic", {"serial, no faults", "overlap only", "kills only"}),
    "w3_clean_before_commit": ("atomic", {"serial, no faults", "kills only", "lost replies only"}),
    "w4_lock_and_exit": ("truthful", {"serial, no faults"}),
    "w5_break_lock": ("atomic", {"serial, no faults", "kills only", "lost replies only"}),
    "w6_early_return": ("cleanup", {"serial, no faults", "overlap only", "lost replies only"}),
    "w7_escaping_errors": ("progress", {"serial, no faults", "kills only", "lost replies only"}),
}


class Solutions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = ProcessPoolExecutor(8)
        cls.addClassCleanup(cls.pool.shutdown)

    def grade(self, path):
        return grade(path.read_text(encoding="utf-8"), pool=self.pool)

    def test_correct_solutions_pass(self):
        for path in sorted((SOL / "reference").glob("*.py")) + sorted((SOL / "alternative").glob("*.py")):
            with self.subTest(path.stem):
                r = self.grade(path)
                self.assertEqual((r["verdict"], r["reward"], r["failures"]), ("pass", 1, {}))
                calls = next(s["max_calls"] for s in r["scenarios"] if s["scenario"] == "limits")
                self.assertLess(calls, MAX_CALLS / 2)

    def test_wrong_solutions_fail_as_documented(self):
        self.assertEqual({p.stem for p in (SOL / "wrong").glob("*.py")}, set(WRONG))
        for name, (kind, passes) in WRONG.items():
            with self.subTest(name):
                r = self.grade(SOL / "wrong" / f"{name}.py")
                self.assertEqual((r["verdict"], r["reward"]), ("fail", 0))
                self.assertIn(kind, r["failures"])
                self.assertEqual({k for k, v in r["attribution"].items() if v == "pass"}, passes)

    def test_grading_is_deterministic(self):
        path = SOL / "wrong" / "w4_lock_and_exit.py"
        a, b = self.grade(path), self.grade(path)
        self.assertEqual(a["failures"], b["failures"])

    def test_hitting_a_limit_is_never_a_pass(self):
        r = grade((SOL / "reference" / "link_commit.py").read_text(), pool=self.pool,
                  attribution=False, max_states=500)
        self.assertEqual((r["verdict"], r["reward"]), ("inconclusive", 0))
        self.assertEqual(len(SCENARIOS) + 1, len(r["scenarios"]))


if __name__ == "__main__":
    unittest.main()
