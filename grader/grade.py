"""Grade a solution.   python -m grader.grade path/to/solution.py [--json FILE]"""
import argparse
import datetime
import hashlib
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from grader.explore import Bounded, explore, limits
from grader.worker import WorkerProgram
from simfs import Model, Violation, check_policy

# name: (groups of overlapping attempts, files, max kills, max lost replies)
# Every interleaving is explored, except in "three", which allows at most PREEMPTIONS.
PREEMPTIONS = {"three": 3}
AUDIT_SAMPLES = 300
SCENARIOS = {
    "overlap":  ([["k7", "c2"], ["x9"]], 2, 2, 1),
    "reader":   ([["k7", "c2", "reader"]], 2, 1, 1),
    "sequence": ([["k7"], ["c2"], ["x9"]], 2, 2, 1),
    "three":    ([["k7", "c2", "x9"]], 1, 0, 0),
}
# The control task: attempts never overlap or die, and errors are accurate.
CONTROL = {
    "serial": ([["k7"], ["c2"], ["x9"]], 2, 0, 0),
    "serial + reader": ([["k7", "reader"], ["c2"]], 2, 0, 0),
}
# Easier conditions, used only to explain a failure. They never affect the reward.
ATTRIBUTION = {
    "serial, no faults": ([["k7"], ["c2"], ["x9"]], 2, 0, 0),
    "overlap only":      ([["k7", "c2"], ["x9"]], 2, 0, 0),
    "kills only":        ([["k7"], ["c2"], ["x9"]], 2, 2, 0),
    "lost replies only": ([["k7"], ["c2"]], 2, 0, 1),
}


def peak_memory_mb():
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("peak", "ws", "a", "b", "c", "d", "e", "f")]
        c = Counters(cb=ctypes.sizeof(Counters))
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.peak / 2**20
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def audit(source, model):
    """Repeat solution runs in a fresh process, in random order.

    Attempts share no memory, so each run must depend only on its own call results.
    Any difference means state leaked between runs.
    """
    seen = sorted(model.next_memo, key=str)
    random.Random(0).shuffle(seen)
    program = WorkerProgram(source, model.nfiles)
    try:
        for attempt, node in seen[:AUDIT_SAMPLES]:
            results, digest = model.nodes[node]
            if program.next(attempt, list(results)) != (*model.next_memo[attempt, node], digest):
                raise Violation("contract", "solution keeps state outside the filesystem")
    finally:
        program.close()


def run_scenario(job):
    source, name, spec, options = job
    start = time.perf_counter()
    program = WorkerProgram(source, spec[1] if spec else 4)
    try:
        if spec:
            groups, nfiles, kills, lost = spec
            model = Model(program, groups, nfiles, kills, lost)
            search = Bounded(model, PREEMPTIONS[name]) if name in PREEMPTIONS else model
            r = explore(search, **options)
            if not r["failures"]:
                audit(source, model)
        else:
            r = limits(program)
    except Violation as v:
        r = {"states": 0, "transitions": 0, "complete": True, "failures": {v.kind: (str(v), [])}}
    finally:
        program.close()
    r.update(scenario=name, seconds=time.perf_counter() - start, solution_runs=program.queries,
             peak_mb=peak_memory_mb())
    return r


def grade(source, attribution=True, pool=None, control=False, **options):
    """Returns a JSON-serializable result. reward is 1 only for a complete, clean search."""
    base = {"sha256": hashlib.sha256(source.encode()).hexdigest()}
    problems = check_policy(source)
    if problems:
        return {**base, "verdict": "fail", "reward": 0, "scenarios": [], "attribution": {},
                "failures": {"contract": {"scenario": "static check", "trace": [],
                                          "message": "contract: " + "; ".join(problems)}}}
    jobs = [(source, n, s, options) for n, s in (CONTROL if control else SCENARIOS).items()]
    if not control:
        jobs.append((source, "limits", None, {}))
    if attribution:
        jobs += [(source, n, s, options) for n, s in ATTRIBUTION.items()]
    if pool:
        results = list(pool.map(run_scenario, jobs))
    else:
        with ProcessPoolExecutor(min(len(jobs), 8)) as p:
            results = list(p.map(run_scenario, jobs))
    main = [r for r in results if r["scenario"] not in ATTRIBUTION]
    failures = {}
    for r in main:
        for kind, (message, trace) in r["failures"].items():
            if kind not in failures or len(trace) < len(failures[kind]["trace"]):
                failures[kind] = {"scenario": r["scenario"], "message": message, "trace": trace}
    verdict = "fail" if failures else "pass" if all(r["complete"] for r in main) else "inconclusive"
    stats = ("scenario", "states", "transitions", "schedules", "complete", "seconds",
             "solution_runs", "peak_mb", "max_calls")
    return {**base, "verdict": verdict, "reward": int(verdict == "pass"), "failures": failures,
            "attribution": {r["scenario"]: "fail" if r["failures"] else
                            "pass" if r["complete"] else "inconclusive"
                            for r in results if r["scenario"] in ATTRIBUTION},
            "scenarios": [{k: r[k] for k in stats if r.get(k) is not None} for r in main]}


def shortest_failure(result):
    return min(result["failures"].values(), key=lambda f: len(f["trace"]), default=None)


def main():
    ap = argparse.ArgumentParser(description="Grade a solution.")
    ap.add_argument("solution", type=Path)
    ap.add_argument("--control", action="store_true", help="grade the control task instead")
    ap.add_argument("--json", type=Path, help="write the full result here")
    ap.add_argument("--record", type=Path, help="append the result to this .jsonl file")
    ap.add_argument("--meta", nargs="*", default=[], metavar="KEY=VALUE",
                    help="stored with --record, e.g. model=... tool=... task=main run=3")
    args = ap.parse_args()
    source = args.solution.read_text(encoding="utf-8")
    result = grade(source, control=args.control, attribution=not args.control)
    print(f"verdict: {result['verdict'].upper()}   reward: {result['reward']}")
    for kind, f in result["failures"].items():
        print(f"\n[{kind}] shortest trace, scenario '{f['scenario']}'")
        print("\n".join("  " + line for line in f["trace"]))
        print("  =>", f["message"])
    if result["failures"] and result["attribution"]:
        print("\nunder easier conditions:")
        for k, v in result["attribution"].items():
            print(f"  {k:18} {v}")
    print()
    for s in result["scenarios"]:
        print("  " + "  ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}"
                               for k, v in s.items()))
    if args.json:
        args.json.write_text(json.dumps(result, indent=2), encoding="utf-8")
    if args.record:
        entry = {"graded_at": datetime.datetime.now().isoformat(timespec="seconds"),
                 "meta": dict(m.split("=", 1) for m in args.meta), "result": result,
                 "source": source}
        with args.record.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    return 0 if result["reward"] else 1


if __name__ == "__main__":
    sys.exit(main())
