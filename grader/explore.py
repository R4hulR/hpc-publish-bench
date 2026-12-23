"""Exhaustive breadth-first exploration of a Model, merging identical states."""
import sys
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "task"))
from simfs import DONE, MAX_ATTEMPTS, MAX_CALLS, MAX_FILES, Model, Violation  # noqa: E402


class Bounded:
    """Restrict a Model to schedules with at most `limit` preemptions.

    A preemption is a switch away from an attempt that could still run.
    """

    def __init__(self, model, limit):
        self.model, self.limit = model, limit

    trace = property(lambda self: self.model.trace,
                     lambda self, value: setattr(self.model, "trace", value))

    def initial(self):
        return (self.model.initial(), None, self.limit)

    def _cost(self, state, last, i):
        return int(last not in (None, i) and state[1][last][0] < DONE)

    def events(self, bounded):
        state, last, left = bounded
        return [e for e in self.model.events(state) if self._cost(state, last, e[1]) <= left]

    def step(self, bounded, event):
        state, last, left = bounded
        return (self.model.step(state, event), event[1], left - self._cost(state, last, event[1]))


def explore(model, max_states=1_000_000, max_seconds=300, stop_at_first=False):
    """Visit every reachable state. Returns a dict describing the search.

    failures maps each violated requirement to (message, shortest trace). A search that
    hits a limit has complete=False and must never be reported as a pass.
    """
    start = time.perf_counter()
    init = model.initial()
    parent, queue = {init: None}, deque([init])
    transitions, terminal, failures, complete = 0, 0, {}, True
    while queue:
        if len(parent) > max_states or time.perf_counter() - start > max_seconds:
            complete = False
            break
        state = queue.popleft()
        try:
            events = model.events(state)
        except Violation as v:
            failures.setdefault(v.kind, (str(v), trace_to(model, parent, state, None)))
            if stop_at_first:
                break
            continue
        if not events:
            terminal += 1
        for event in events:
            transitions += 1
            try:
                new = model.step(state, event)
            except Violation as v:
                if v.kind not in failures:
                    failures[v.kind] = (str(v), trace_to(model, parent, state, event))
                continue
            if new not in parent:
                parent[new] = (state, event)
                queue.append(new)
        if failures and stop_at_first:
            break
    return {"states": len(parent), "transitions": transitions, "terminal": terminal,
            "seconds": time.perf_counter() - start, "complete": complete, "failures": failures,
            "schedules": count_schedules(model, parent) if complete and not failures else None}


def trace_to(model, parent, state, event):
    events = [event] if event else []
    while parent[state]:
        state, e = parent[state]
        events.append(e)
    model.trace = []
    try:
        for e in reversed(events):
            state = model.step(state, e)
    except Violation:
        pass
    trace, model.trace = model.trace, None
    return trace


def count_schedules(model, parent):
    """How many distinct event sequences the merged graph stands for."""
    root = next(iter(parent))
    memo, stack = {}, [root]
    while stack:
        s = stack[-1]
        succ = [] if s in memo else [model.step(s, e) for e in model.events(s)]
        todo = [t for t in succ if t not in memo]
        if todo:
            stack.extend(todo)
        else:
            memo.setdefault(s, sum(memo[t] for t in succ) if succ else 1)
            stack.pop()
    return memo[root]


def limits(program):
    """Directed schedules at the documented maximum: 8 attempts, 4 files.

    For every step count n: seven attempts are killed after n steps, one after another or
    while overlapping, then the eighth runs alone. Also, all eight overlap, pause after n
    steps and then finish in turn. Checks the call limit and cleanup at full scale.
    """
    names = ["k7", "c2", "x9", "m4", "b1", "z3", "f8", "d5"][:MAX_ATTEMPTS]
    models = {
        "sequential kills": Model(program, [[n] for n in names], MAX_FILES, kills=99),
        "overlapping kills": Model(program, [names[:-1], names[-1:]], MAX_FILES, kills=99),
        "all overlap": Model(program, [names], MAX_FILES),
    }
    failures, transitions, runs = {}, 0, 0
    for label, model in models.items():
        for n in range(1, 3 * MAX_CALLS):
            state, model.trace, reached = model.initial(), [], False
            runs += 1
            try:
                for i in range(len(names) - 1):
                    for _ in range(n):
                        if state[1][i][0] < DONE:
                            state = model.step(state, ("step", i))
                            transitions += 1
                    if state[1][i][0] < DONE:
                        reached = True
                        if label == "sequential kills":
                            state = model.step(state, ("kill", i))
                if label == "overlapping kills":
                    for i in range(len(names) - 1):
                        if state[1][i][0] < DONE:
                            state = model.step(state, ("kill", i))
                for i in range(len(names)):
                    while state[1][i][0] < DONE:
                        state = model.step(state, ("step", i))
                        transitions += 1
            except Violation as v:
                if v.kind not in failures or len(model.trace) < len(failures[v.kind][1]):
                    failures[v.kind] = (str(v), model.trace)
                if v.kind == "contract":
                    break
            if not reached:
                break
    return {"states": sum(len(m.fs_list) for m in models.values()), "transitions": transitions,
            "schedules": runs, "complete": True, "failures": failures,
            "max_calls": max(len(r) for m in models.values() for r, _ in m.nodes)}
