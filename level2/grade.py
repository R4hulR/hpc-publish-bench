"""Grade a Level 2 solution.   python -m level2.grade path/to/solution.py

Level 1's search, reporting and command line are reused. Only the simulator, the scenarios
and the full-scale test differ. Levels 1 and 2 cannot be graded in the same process.
"""
import sys

from level2.worker import WorkerProgram  # loads Level 2's simfs first
import grader.grade as base
from simfs import DONE, MAX_ATTEMPTS, MAX_FILES, Model, Violation

# name: (groups of overlapping attempts, files, max kills, max lost replies)
base.SCENARIOS = {
    "late writer":   ([["k7@1", "c2@2"], ["x9@1"]], 2, 2, 1),
    "reader":        ([["k7@1", "c2@2", "reader"]], 2, 1, 1),
    "same version":  ([["k7@1", "m4@1", "c2@2", "reader"]], 1, 0, 0),
    "three writers": ([["k7@1", "m4@1", "c2@2"], ["x9@2"]], 1, 1, 1),
    "history":       ([["k7@1"], ["c2@3"], ["x9@2"], ["m4@3"]], 1, 2, 1),
}
base.PREEMPTIONS = {"same version": 3, "three writers": 2}
base.ATTRIBUTION = {
    "serial, no faults":   ([["k7@1"], ["c2@2"], ["x9@1"]], 2, 0, 0),
    "overlapping writers": ([["k7@1", "c2@2"], ["x9@2"]], 2, 0, 0),
    "overlapping reader":  ([["k7@1", "c2@2", "reader"]], 2, 0, 0),
    "kills only":          ([["k7@1"], ["c2@2"], ["x9@1"]], 2, 2, 0),
    "lost replies only":   ([["k7@1"], ["c2@2"]], 2, 0, 1),
}
base.CONTROL = {"serial": base.ATTRIBUTION["serial, no faults"]}


def limits(program):
    """Directed schedules at the documented maximum: 8 attempts, 8 versions, 4 files."""
    ids = ["k7", "c2", "x9", "m4", "b1", "z3", "f8", "d5"][:MAX_ATTEMPTS]
    up = [f"{a}@{v}" for v, a in enumerate(ids, 1)]
    down = up[-2::-1] + up[-1:]                 # 7, 6, ... 1, then 8
    failures, transitions, runs, models = {}, 0, 0, []

    def run(model, events):
        nonlocal transitions, runs
        if failures:
            return                              # one counterexample is enough
        state, model.trace = model.initial(), []
        runs += 1
        try:
            for what, i, count in events:
                while count and state[1][i][0] < DONE:
                    state = model.step(state, (what, i))
                    transitions, count = transitions + 1, count - 1
        except Violation as v:
            failures[v.kind] = (str(v), model.trace)

    last, forever = len(ids) - 1, -1
    for names in (up, down):
        for groups in ([[n] for n in names], [names[:-1], names[-1:]]):
            model = Model(program, groups, MAX_FILES, kills=99)
            models.append(model)
            for n in range(1, 40):              # abandon seven attempts after n steps
                stops = [("step", i, n) for i in range(last)]
                kills = [("kill", i, 1) for i in range(last)]
                order = [e for pair in zip(stops, kills) for e in pair] if len(groups) > 2 \
                    else stops + kills
                run(model, order + [("step", last, forever)])
    # A new version appears every time the reader has made n more calls.
    model = Model(program, [up + ["reader"]], MAX_FILES)
    models.append(model)
    for n in range(1, 12):
        run(model, [e for i in range(len(up)) for e in (("step", i, forever), ("step", len(up), n))]
            + [("step", len(up), forever)])
    return {"states": sum(len(m.fs_list) for m in models), "transitions": transitions,
            "schedules": runs, "complete": True, "failures": failures,
            "max_calls": max(len(r) for m in models for r, _ in m.nodes)}


base.WorkerProgram, base.limits = WorkerProgram, limits
_run_scenario = base.run_scenario


def run_scenario(job):
    """Defined here so that pool processes import this module and get the settings above."""
    return _run_scenario(job)


base.run_scenario = run_scenario
grade = base.grade

if __name__ == "__main__":
    sys.exit(base.main())
