"""Compare the simulated filesystem with a real Linux one. Run on Linux.

    python tests/check_real_fs.py [directory]

Random calls are applied to both; results, error codes and final contents must match.
This checks basic call semantics only. Lost replies and kills are not reproduced here.
"""
import errno
import os
import random
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "task"))
from simfs import EMPTY_FS, ROOT, fs_apply  # noqa: E402


def real(base, op):
    paths = [str(base) + p[len(ROOT):] for p in op[1:] if isinstance(p, str)]
    try:
        if op[0] == "write_file":
            with open(paths[0], "wb") as f:
                f.write(op[2])
            return ("ok", None)
        if op[0] == "read_file":
            with open(paths[0], "rb") as f:
                return ("ok", f.read())
        if op[0] == "listdir":
            return ("ok", sorted(os.listdir(paths[0])))
        if op[0] == "exists":
            return ("ok", os.path.exists(paths[0]))
        getattr(os, op[0])(*paths)
        return ("ok", None)
    except OSError as e:
        return ("err", errno.errorcode[e.errno])


def simulated(state, op):
    for phase in range(3 if op[0] == "write_file" else 1):
        state, r = fs_apply(state, 0, op, phase)
        if r[0] == "err":
            return state, ("err", errno.errorcode[r[1]])
    return state, r


def main():
    where, rng, calls, errors = sys.argv[1] if len(sys.argv) > 1 else None, random.Random(3), 0, {}
    names = ["a", "b", "d", "d/a", "d/b", "d/e", "d/e/a", "a/x"]
    for _ in range(3000):
        base, state = Path(tempfile.mkdtemp(dir=where)), EMPTY_FS
        for _ in range(25):
            name = rng.choice(["mkdir"] * 2 + ["write_file"] * 2 + ["link", "rename", "rename", "unlink",
                              "rmdir", "listdir", "read_file", "exists"])
            args = [f"{ROOT}/{rng.choice(names)}"]
            if name in ("link", "rename"):
                args.append(f"{ROOT}/{rng.choice(names)}")
            if name == "write_file":
                args.append(bytes(rng.randrange(256) for _ in range(rng.randrange(6))))
            op = (name, *args)
            state, got = simulated(state, op)
            want = real(base, op)
            calls += 1
            if want[0] == "err":
                errors[want[1]] = errors.get(want[1], 0) + 1
            if got != want:
                sys.exit(f"MISMATCH {op}: simulator {got}, real {want}")
        for path, k in state[0]:
            p = str(base) + path[len(ROOT):]
            assert os.path.isdir(p) if k < 0 else open(p, "rb").read() == state[1][k], path
        shutil.rmtree(base)
    print(f"{calls} calls match, including errors {errors}")


if __name__ == "__main__":
    main()
