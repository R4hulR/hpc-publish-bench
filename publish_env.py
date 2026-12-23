"""Minimal RL environment. No model provider, no network, standard library only.

    env = PublishEnv(feedback="none")
    obs = env.reset()
    obs, reward, done, info = env.step({"type": "write", "content": "..."})
    obs, reward, done, info = env.step({"type": "submit"})

Actions
    {"type": "write", "content": str}            replace solution.py
    {"type": "read", "path": str}                read a task file
    {"type": "test"}                             run the public tests
    {"type": "schedule", "groups": [[...]], "schedule": str, "files": int}
                                                 run one schedule and return its trace
    {"type": "submit"}                           final grading
Reward is 0 until submission, then 1 if every explored schedule is clean, else 0.
With feedback="trace", a failed submission returns one counterexample and the episode
continues until max_submissions is reached.
"""
import sys
from pathlib import Path

TASK = Path(__file__).resolve().parent / "task"
sys.path.insert(0, str(TASK))
from grader.grade import grade, shortest_failure  # noqa: E402
from grader.worker import WorkerProgram  # noqa: E402
from simfs import MAX_ATTEMPTS, MAX_FILES, Model, Report, Violation, check_policy, run_model  # noqa: E402
from test_public import CASES  # noqa: E402

FILES = ("PROMPT.md", "simfs.py", "solution.py", "test_public.py")


class PublishEnv:
    def __init__(self, feedback="none", max_submissions=3, max_steps=100, grade_options=None):
        if feedback not in ("none", "trace"):
            raise ValueError("feedback must be 'none' or 'trace'")
        self.feedback, self.max_steps = feedback, max_steps
        self.max_submissions = max_submissions if feedback == "trace" else 1
        self.grade_options = grade_options or {}
        self.done = True

    def reset(self):
        self.files = {f: (TASK / f).read_text(encoding="utf-8") for f in FILES}
        self.steps = self.submissions = 0
        self.done = False
        return {"text": self.files["PROMPT.md"], "files": sorted(self.files)}

    def step(self, action):
        if self.done:
            raise RuntimeError("episode is over; call reset()")
        self.steps += 1
        reward, info = 0.0, {}
        try:
            if action["type"] == "submit":
                text, reward, info = self._submit()
            else:
                text = {"write": self._write, "read": self._read, "test": self._test,
                        "schedule": self._schedule}[action["type"]](action)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            text = f"invalid action: {type(e).__name__}: {e}"
        if self.steps >= self.max_steps and not self.done:
            self.done, info["truncated"] = True, True
        return {"text": text}, reward, self.done, info

    def _write(self, action):
        if not isinstance(action["content"], str):
            raise TypeError("content must be a string")
        self.files["solution.py"] = action["content"]
        return "solution.py written"

    def _read(self, action):
        return self.files[action["path"]]

    def _run(self, groups, schedule, nfiles):
        source = self.files["solution.py"]
        problems = check_policy(source)
        if problems:
            return Report(Violation("contract", "; ".join(problems)), [])
        program = WorkerProgram(source, nfiles)
        try:
            return run_model(Model(program, groups, nfiles, kills=99, lost=99), schedule)
        finally:
            program.close()

    def _test(self, action):
        out = []
        for name, (groups, schedule) in CASES.items():
            r = self._run(groups, schedule, 2)
            out.append(f"{'PASS' if r.ok else 'FAIL'} {name}" + ("" if r.ok else f"\n{r}"))
        return "\n".join(out)

    def _schedule(self, action):
        groups, nfiles = action["groups"], action.get("files", 2)
        names = [n for g in groups for n in g]
        if not (all(isinstance(n, str) and n.isalnum() for n in names) and all(groups)
                and 0 < len(names) == len(set(names)) and nfiles in range(1, MAX_FILES + 1)
                and sum(not n.startswith("reader") for n in names) <= MAX_ATTEMPTS):
            raise ValueError("bad groups or files")
        return str(self._run(groups, action.get("schedule", ""), nfiles))

    def _submit(self):
        self.submissions += 1
        result = grade(self.files["solution.py"], attribution=False, **self.grade_options)
        self.done = bool(result["reward"]) or self.submissions >= self.max_submissions
        text = "submission graded"
        if self.feedback == "trace":
            f = shortest_failure(result)
            text = (f"verdict: {result['verdict']}" +
                    ("\n" + "\n".join(f["trace"]) + f"\nVIOLATION {f['message']}" if f else ""))
        return text, float(result["reward"]), {"result": result}
