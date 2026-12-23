"""Environment API, evaluation directory and prompt consistency."""
import runpy
import tempfile
import unittest
from pathlib import Path

import publish_env
import simfs
from make_eval import REPO, TASKS, build

GOOD = (REPO / "solutions" / "reference" / "rename_dir.py").read_text(encoding="utf-8")
BAD = (REPO / "solutions" / "wrong" / "w4_lock_and_exit.py").read_text(encoding="utf-8")


class Environment(unittest.TestCase):
    def test_full_episode(self):
        env = publish_env.PublishEnv()
        with self.assertRaises(RuntimeError):
            env.step({"type": "test"})
        self.assertIn("Requirements", env.reset()["text"])
        self.assertIn("FAIL", env.step({"type": "test"})[0]["text"])
        env.step({"type": "write", "content": GOOD})
        self.assertNotIn("FAIL", env.step({"type": "test"})[0]["text"])
        obs, reward, done, _ = env.step(
            {"type": "schedule", "groups": [["a", "b"], ["c"]], "schedule": "a*2 b b! b a#"})
        self.assertIn("REPLY LOST", obs["text"])
        self.assertEqual((reward, done), (0.0, False))
        obs, reward, done, info = env.step({"type": "submit"})
        self.assertEqual((reward, done, info["result"]["verdict"]), (1.0, True, "pass"))
        with self.assertRaises(RuntimeError):
            env.step({"type": "submit"})

    def test_feedback_modes(self):
        env = publish_env.PublishEnv()
        env.reset()
        env.step({"type": "write", "content": BAD})
        obs, reward, done, _ = env.step({"type": "submit"})
        self.assertEqual((obs["text"], reward, done), ("submission graded", 0.0, True))
        env = publish_env.PublishEnv(feedback="trace", max_submissions=2)
        env.reset()
        env.step({"type": "write", "content": BAD})
        obs, reward, done, _ = env.step({"type": "submit"})
        self.assertIn("VIOLATION truthful", obs["text"])
        self.assertEqual((reward, done), (0.0, False))
        env.step({"type": "write", "content": GOOD})
        self.assertEqual(env.step({"type": "submit"})[1:3], (1.0, True))

    def test_bad_actions_do_not_crash_or_leak(self):
        env = publish_env.PublishEnv(max_steps=9)
        env.reset()
        for action in ({}, {"type": "nope"}, {"type": "write", "content": 3}, "text",
                       {"type": "read", "path": "../grader/grade.py"},
                       {"type": "schedule", "groups": [], "schedule": "x"},
                       {"type": "schedule", "groups": [["a"]], "schedule": "zz"},
                       {"type": "schedule", "groups": [["a"]], "files": 99}):
            obs, reward, done, _ = env.step(action)
            self.assertIn("invalid action", obs["text"])
            self.assertEqual((reward, done), (0.0, False))
        _, _, done, info = env.step({"type": "read", "path": "solution.py"})
        self.assertTrue(done and info["truncated"])


class PublicTests(unittest.TestCase):
    """Public schedules must work for solutions of any length."""

    INSTANT = ("def run_attempt(fs, root, attempt_id, compute):\n    pass\n"
               "def read_result(fs, root):\n    return None\n")

    def test_any_solution_length(self):
        correct = [p.read_text(encoding="utf-8") for d in ("reference", "alternative")
                   for p in sorted((REPO / "solutions" / d).glob("*.py"))]
        # publishes in as few steps as possible (write, link); not a complete solution
        shortest = ("def run_attempt(fs, root, attempt_id, compute):\n"
                    "    fs.write_file(root + '/' + attempt_id, compute()['part_0.dat'])\n"
                    "def read_result(fs, root):\n    return None\n")
        for task in TASKS:
            cases = runpy.run_path(str(TASKS[task]["test_public.py"]))["CASES"]
            for source in correct + [shortest, self.INSTANT]:
                for name, (groups, schedule) in cases.items():
                    with self.subTest(task=task, case=name, source=source[:40]):
                        model = simfs.Model(simfs.LocalProgram(source, 2), groups, 2, 99, 99)
                        report = simfs.run_model(model, schedule)       # must not raise
                        if source in correct:
                            self.assertTrue(report.ok, report)

    def test_tokens_after_the_end_are_skipped(self):
        model = simfs.Model(simfs.LocalProgram(GOOD, 1), [["a"], ["b"]], 1, 99, 99)
        report = simfs.run_model(model, "a*500 a a! a# a* b*500")
        self.assertTrue(report.ok, report)
        self.assertNotIn("KILLED", "".join(report.trace))


class EvaluationDirectory(unittest.TestCase):
    def test_contains_only_allowed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path in build(tmp, {"main": 1, "control": 1}):
                self.assertEqual({p.name for p in path.rglob("*")}, set(TASKS["main"]))
                text = "".join(p.read_text(encoding="utf-8") for p in path.iterdir())
                for secret in ("grader", "solutions/", "COMMIT", "stage.", "tmp.", str(REPO), "publish_env"):
                    self.assertNotIn(secret, text)
            with self.assertRaises(FileExistsError):
                build(tmp, {"main": 1})
        with self.assertRaises(SystemExit):
            build(REPO / "x", {"main": 1})

    def test_refuses_to_ship_a_submitted_solution(self):
        path = REPO / "task" / "solution.py"
        starter = path.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                path.write_text(GOOD, encoding="utf-8")
                with self.assertRaises(SystemExit):
                    build(tmp, {"main": 1})
            finally:
                path.write_bytes(starter)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_prompt_states_the_real_limits(self):
        for prompt in (TASKS["main"]["PROMPT.md"], TASKS["control"]["PROMPT.md"]):
            text = prompt.read_text(encoding="utf-8")
            for fact in (f"within {simfs.MAX_CALLS} filesystem calls", f"1 to {simfs.MAX_FILES} files",
                         f"At most {simfs.MAX_ATTEMPTS} attempts", f"S + {simfs.STORAGE_SLACK}"):
                self.assertIn(fact, text.replace("\n   ", " "))
            for module in simfs.ALLOWED_IMPORTS:
                self.assertIn(f"`{module}`", text)


if __name__ == "__main__":
    unittest.main()
