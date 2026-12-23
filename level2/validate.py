"""Validate the Level 2 grader.   python -m level2.validate [Solutions|Mutants|Consistency|Folders]

Not named test_*.py because Level 1's tests must not load Level 2's simulator.
"""
import itertools
import random
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from level2.grade import base, grade, run_scenario
from level2.make_eval import FILES, build
from simfs import ALLOWED_IMPORTS, MAX_ATTEMPTS, MAX_CALLS, MAX_FILES, STORAGE_SLACK, Model, Violation, check_policy
from tests.test_mutants import mutants

SCENARIOS = base.SCENARIOS
SOL = Path(__file__).resolve().parent / "solutions"
WRONG = {
    "w1_no_recheck": "identity", "w2_rename_over": "rollback", "w3_clean_all_staging": "progress",
    "w4_reader_no_retry": "rollback", "w5_dirs_no_recheck": "atomic",
    "w6_never_supersedes": "cleanup", "w7_stale_returns_early": "cleanup", "w8_write_once": "truthful",
}
UNREACHABLE = "guard that is never reached when the algorithm is correct"
EMPTY_DIR = "leaves only empty directories, which the byte-based cleanup rule allows"
COVERED = "the re-check already rejects a version that was deleted"
EQUIVALENT = {
    ("link_version", "line 43: delete if newest < version:"): UNREACHABLE,
    ("link_version", "line 44: delete raise RuntimeError('not published')"): UNREACHABLE,
    ("link_version", "line 60: delete continue"): COVERED,
    ("version_dirs", "line 24: delete _try(fs.rmdir, d)"): EMPTY_DIR,
    ("version_dirs", "line 39: delete if newest < version:"): UNREACHABLE,
    ("version_dirs", "line 40: delete raise RuntimeError('not published')"): UNREACHABLE,
    ("version_dirs", "line 57: delete continue"): COVERED,
}


def read(path):
    return path.read_text(encoding="utf-8")


def grade_all(sources, **options):
    with ProcessPoolExecutor(14) as pool, ThreadPoolExecutor(5) as threads:
        return list(threads.map(lambda s: grade(s, pool=pool, **options), sources))


def is_caught(source):
    """Same verdict as grade(), but stops at the first scenario that fails."""
    if check_policy(source):
        return True
    for name in ("limits", "history", "late writer", "reader", "same version", "three writers"):
        r = run_scenario((source, name, SCENARIOS.get(name), {"stop_at_first": True}))
        if r["failures"]:
            return True
        assert r["complete"], name
    return False


class Solutions(unittest.TestCase):
    def test_references_pass(self):
        paths = sorted((SOL / "reference").glob("*.py"))
        for path, r in zip(paths, grade_all([read(p) for p in paths], attribution=False)):
            with self.subTest(path.stem):
                self.assertEqual((r["verdict"], r["failures"]), ("pass", {}))
                calls = next(s["max_calls"] for s in r["scenarios"] if s["scenario"] == "limits")
                self.assertLess(calls, MAX_CALLS / 2)

    def test_wrong_solutions_fail_as_intended(self):
        self.assertEqual({p.stem for p in (SOL / "wrong").glob("*.py")}, set(WRONG))
        for (name, kind), r in zip(WRONG.items(),
                                   grade_all([read(SOL / "wrong" / f"{n}.py") for n in WRONG])):
            with self.subTest(name):
                self.assertEqual((r["verdict"], r["reward"]), ("fail", 0))
                self.assertIn(kind, r["failures"])
                if name not in ("w6_never_supersedes", "w8_write_once"):
                    self.assertEqual(r["attribution"]["serial, no faults"], "pass")

    def test_cheats_get_no_reward(self):
        run = "def run_attempt(fs, root, version, attempt_id, compute):\n"
        good = read(SOL / "reference" / "link_version.py")
        cheats = {
            "truthful": run + "    pass\ndef read_result(fs, root):\n    return None\n",
            "atomic": good.replace("return version, _unpack", "return 1, _unpack"),
            "contract": good.replace("import json", "import os, json"),
            "progress": good.replace("        try:\n            blob", "        fs.exists(root)\n"
                                     "        if version == 1:\n            continue\n"
                                     "        try:\n            blob"),
        }
        for (kind, source), r in zip(cheats.items(), grade_all(
                cheats.values(), attribution=False, stop_at_first=True)):
            with self.subTest(kind):
                self.assertNotEqual(source, good)
                self.assertEqual(r["reward"], 0)
                self.assertIn(kind, r["failures"])


class Mutants(unittest.TestCase):
    def test_every_harmful_mutant_is_caught(self):
        jobs = [(name, label, src) for name in ("link_version", "version_dirs")
                for label, src in mutants(read(SOL / "reference" / f"{name}.py"))]
        with ProcessPoolExecutor(18) as pool:
            caught = list(pool.map(is_caught, [j[2] for j in jobs]))
        survivors = {(n, label) for (n, label, _), c in zip(jobs, caught) if not c}
        print(f"\n{len(jobs)} mutants, {len(jobs) - len(survivors)} caught, {len(survivors)} equivalent")
        self.assertEqual(survivors, set(EQUIVALENT))


class Consistency(unittest.TestCase):
    """The online check must agree with trying every order of the operations."""

    @staticmethod
    def brute_force(attempts, reads):
        # attempts: (end or inf, version, name), all begun at time -1; an unfinished one may
        # never take effect. reads: (start, end, name or None).
        items = [(-1, end, "publish", name) for end, name in attempts] + \
                [(s, e, "read", name) for s, e, name in reads]
        for order in itertools.permutations(items):
            if any(a[0] > b[1] for a, b in itertools.combinations(order, 2)):
                continue
            current = None
            for _, _, kind, name in order:
                if kind == "publish":
                    if current is None or int(name[-1]) > int(current[-1]):
                        current = name
                elif name != current:
                    break
            else:
                return True
        return False

    @staticmethod
    def online(attempts, reads):
        monitor, began = ((), 0), {}
        points = sorted([(s, 0, i) for i, (s, _, _) in enumerate(reads)] +
                        [(e, 1, i) for i, (_, e, _) in enumerate(reads)] +
                        [(e, 2, i) for i, (e, _) in enumerate(attempts) if e < float("inf")])
        try:
            for _, what, i in points:
                if what == 0:
                    began[i] = monitor[1]
                elif what == 1:
                    monitor = Model.observe(monitor, reads[i][2], began[i])
                else:
                    monitor = (monitor[0], max(monitor[1], int(attempts[i][1][-1])))
            return True
        except Violation:
            return False

    def test_agrees_with_brute_force(self):
        rng, seen = random.Random(4), {True: 0, False: 0}
        for _ in range(6000):
            names = rng.sample(["a@1", "b@1", "c@2", "d@2"], rng.randint(2, 3))
            count = rng.randint(1, 3)
            times = rng.sample(range(100), 2 * count + len(names))
            attempts = [(times.pop() if rng.random() < .4 else float("inf"), n) for n in names]
            reads = [(*sorted((times.pop(), times.pop())), rng.choice([None, *names]))
                     for _ in range(count)]
            expected = self.brute_force(attempts, reads)
            seen[expected] += 1
            self.assertEqual(self.online(attempts, reads), expected, (attempts, reads))
        self.assertGreater(min(seen.values()), 1000)


class Folders(unittest.TestCase):
    def test_only_task_files_and_no_hints(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path in build(tmp, 2):
                self.assertEqual({p.name for p in path.rglob("*")}, set(FILES))
                text = "".join(read(p) for p in path.iterdir()).lower()
                for hint in ("grader", "solutions/", "result.{", "tmp.{", "re-check", "recheck",
                             "level 2", "level2", str(SOL.parent.parent).lower()):
                    self.assertNotIn(hint, text)

    def test_prompt_states_the_real_limits(self):
        text = " ".join(read(FILES["PROMPT.md"]).split())
        for fact in (f"within {MAX_CALLS} filesystem calls", f"1 to {MAX_FILES} files",
                     f"At most {MAX_ATTEMPTS} attempts", f"S + {STORAGE_SLACK}",
                     *(f"`{m}`" for m in ALLOWED_IMPORTS)):
            self.assertIn(fact, text)


if __name__ == "__main__":
    unittest.main()
