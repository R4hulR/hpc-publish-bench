"""Check the simulator and the search itself, independently of the graded solutions."""
import itertools
import random
import unittest
from pathlib import Path

from grader.explore import explore
from simfs import LocalProgram, Model, Violation, run_model, stored_bytes
import simfs

SOL = Path(__file__).resolve().parent.parent / "solutions"
GROUPS = [["k7", "c2"], ["x9"]]


def program(name, nfiles=1):
    return LocalProgram((SOL / f"{name}.py").read_text(encoding="utf-8"), nfiles)


def toy(body, nfiles=1):
    return LocalProgram("def run_attempt(fs, root, attempt_id, compute):\n" + body +
                        "\ndef read_result(fs, root):\n    return None\n", nfiles)


def brute_force_linearizable(ops):
    """Try every order of the operations plus one publication event."""
    items = list(ops) + [(float("-inf"), float("inf"), "publish", None)]
    values = {o[3] for o in ops if o[2] == "read" and o[3]} or {"A"}
    for order in itertools.permutations(items):
        if any(a[0] > b[1] for a, b in itertools.combinations(order, 2)):
            continue                                    # contradicts real-time order
        for v in values:
            register, ok = None, True
            for _, _, kind, value in order:
                if kind == "publish":
                    register = v
                elif kind == "read":
                    ok &= value == register
                else:
                    ok &= register is not None          # a returned attempt implies a result
            if ok:
                return True
    return False


def monitor_accepts(ops):
    monitor, must_see = (None, False), {}
    points = sorted([(o[0], 0, i) for i, o in enumerate(ops)] + [(o[1], 1, i) for i, o in enumerate(ops)])
    try:
        for _, is_response, i in points:
            if not is_response:
                must_see[i] = monitor[0] is not None or monitor[1]
            elif ops[i][2] == "read":
                monitor = Model.observe(monitor, ops[i][3], must_see[i])
            else:
                monitor = (monitor[0], True)
        return True
    except Violation:
        return False


class Linearizability(unittest.TestCase):
    def test_monitor_matches_brute_force(self):
        rng, seen = random.Random(1), {True: 0, False: 0}
        for _ in range(4000):
            n = rng.randint(1, 4)
            times = rng.sample(range(100), 2 * n)
            ops = []
            for i in range(n):
                start, end = sorted(times[2 * i:2 * i + 2])
                kind = rng.choice(["read", "read", "attempt"])
                ops.append((start, end, kind, rng.choice([None, "A", "A", "B"]) if kind == "read" else None))
            expected = brute_force_linearizable(ops)
            seen[expected] += 1
            self.assertEqual(monitor_accepts(ops), expected, ops)
        self.assertGreater(min(seen.values()), 500)     # both outcomes are well covered


class Search(unittest.TestCase):
    def unmerged(self, model):
        """Enumerate every event sequence with no state merging."""
        count, ends, kinds, stack = 0, set(), set(), [model.initial()]
        while stack:
            s = stack.pop()
            events = model.events(s)
            if not events:
                count += 1
                ends.add(s)
            for e in events:
                try:
                    stack.append(model.step(s, e))
                except Violation as v:
                    kinds.add(v.kind)
        return count, ends, kinds

    def test_merging_loses_nothing(self):
        cases = [("alternative/single_file", [["k7", "c2"]], 0, 0),
                 ("alternative/single_file", [["k7"], ["c2"], ["x9"]], 2, 1),
                 ("wrong/w4_lock_and_exit", [["k7", "c2"]], 1, 1),
                 ("wrong/w6_early_return", [["k7"], ["c2"], ["x9"]], 2, 0),
                 ("reference/rename_dir", [["k7"], ["c2"]], 1, 1)]
        for name, groups, kills, lost in cases:
            with self.subTest(name):
                count, ends, kinds = self.unmerged(Model(program(name), groups, 1, kills, lost))
                r = explore(Model(program(name), groups, 1, kills, lost))
                self.assertEqual(set(r["failures"]), kinds)
                self.assertEqual(r["terminal"], len(ends))
                if not kinds:
                    self.assertEqual(r["schedules"], count)

    def test_random_walks_agree_with_search(self):
        rng = random.Random(2)
        for name in ("reference/link_commit", "reference/rename_dir", "alternative/helping"):
            model = Model(program(name, 2), GROUPS, 2, 2, 1)
            for _ in range(1500):
                s = model.initial()
                while events := model.events(s):
                    s = model.step(s, rng.choice(events))   # raises on a violation


class FaultSemantics(unittest.TestCase):
    def test_other_attempts_can_run_between_execution_and_resend(self):
        p = toy("    try:\n        fs.mkdir(root + '/d')\n    except FileExistsError:\n"
                "        fs.rmdir(root + '/d')\n    fs.exists(root)\n")
        r = run_model(Model(p, [["k7", "c2"]], 1, 9, 9), "k7! c2 c2 k7", finish=False)
        self.assertEqual([line.split(None, 1)[1] for line in r.trace[:3]],
                         ["mkdir(d) -> ok [REPLY LOST]", "mkdir(d) -> EEXIST", "rmdir(d) -> ok"])
        self.assertIn("mkdir(d) -> ok [resend]", r.trace[3])

    def test_kill_inside_write_leaves_partial_file(self):
        p = toy("    fs.write_file(root + '/f', b'x' * 100)\n")
        for steps, size in ((1, 0), (2, 50)):
            m = Model(p, [["k7"], ["c2"]], 1, 9, 9)
            s = m.initial()
            for e in [("step", 0)] * steps + [("kill", 0)]:
                s = m.step(s, e)
            self.assertEqual(stored_bytes(m.fs_list[s[0]]), size)

    def test_write_follows_a_renamed_or_removed_file(self):
        fs, _ = simfs.fs_apply(simfs.EMPTY_FS, 0, ("write_file", "/job/a", b"1234"))
        moved, _ = simfs.fs_apply(fs, 1, ("rename", "/job/a", "/job/b"))
        gone, _ = simfs.fs_apply(fs, 1, ("unlink", "/job/a"))
        for state, total in ((moved, 4), (gone, 0)):
            for phase in (1, 2):
                state, _ = simfs.fs_apply(state, 0, ("write_file", "/job/a", b"1234"), phase)
            self.assertEqual(stored_bytes(state), total)


class ChecksAreNecessary(unittest.TestCase):
    """Sabotage one part of the checker; a wrong solution must then slip through."""

    def kinds(self, name, kills=2, lost=1):
        return set(explore(Model(program(name), GROUPS, 1, kills, lost))["failures"])

    def test_without_observation(self):
        self.assertIn("stable", self.kinds("wrong/w1_check_then_rename"))
        original = Model.observe
        Model.observe = staticmethod(lambda monitor, value, must_see: monitor)
        self.addCleanup(setattr, Model, "observe", staticmethod(original))
        self.assertNotIn("stable", self.kinds("wrong/w1_check_then_rename"))

    def test_without_storage_check(self):
        self.assertEqual(self.kinds("wrong/w6_early_return"), {"cleanup"})
        original = simfs.STORAGE_SLACK
        simfs.STORAGE_SLACK = 10**9
        self.addCleanup(setattr, simfs, "STORAGE_SLACK", original)
        self.assertEqual(self.kinds("wrong/w6_early_return"), set())

    def test_without_kills_or_lost_replies(self):
        self.assertEqual(self.kinds("wrong/w6_early_return", kills=0), set())
        self.assertEqual(self.kinds("wrong/w2_trust_link_error", lost=0), set())


if __name__ == "__main__":
    unittest.main()
