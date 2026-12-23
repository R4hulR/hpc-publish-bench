"""Deterministic simulator for the versioned-publication task.

Run one schedule of your choice against solution.py:

    from simfs import run_schedule
    report = run_schedule("solution.py", [["k7@1", "c2@2"], ["x9@2"]], "k7@1*3 c2@2 c2@2* k7@1#")
    print(report)

"k7@1" is the attempt with attempt_id "k7" for version 1. The second argument lists groups of attempts. A group starts once every attempt in
the previous group has returned or been killed. Attempts within a group overlap.
A name starting with "reader" runs read_result instead of run_attempt.

Schedule tokens (a = an attempt name):
    a      run a's next step           a*3   run three steps     a*   run a until it ends
    a!     run a's next call on the server but lose the reply. a's next step resends it.
    a#     kill a
Tokens for an attempt that has already ended are skipped. When the tokens run out, the
remaining attempts run to completion one by one.

One filesystem call is one step, except write_file, which is three (create/truncate,
first half, second half). After every step the simulator also performs an instantaneous
read_result, as a downstream job could.
"""
import ast
import errno
import hashlib
import os
import posixpath
import re
import sys

ROOT = "/job"
MAX_CALLS = 200
MAX_FILES = 4
MAX_ATTEMPTS = 8
STORAGE_SLACK = 1024
FILE_SIZE = 4096

RESENDABLE = frozenset({"mkdir", "link", "rename", "unlink", "rmdir"})
MUTATING = RESENDABLE | {"write_file"}
ALLOWED_IMPORTS = frozenset(
    "__future__ base64 binascii collections contextlib dataclasses enum errno functools "
    "hashlib itertools json operator posixpath re string struct textwrap typing zlib".split())
FORBIDDEN_NAMES = frozenset(
    "open exec eval compile __import__ input globals locals vars breakpoint "
    "getattr setattr delattr __builtins__ __loader__ __spec__".split())
FORBIDDEN_ATTRIBUTES = frozenset("sys os builtins modules codecs open system".split())


def make_outputs(attempt, nfiles):
    """Synthetic job output: incompressible, same names and sizes, different contents."""
    return {f"part_{i}.dat": hashlib.shake_256(f"{attempt}/{i}".encode()).digest(FILE_SIZE)
            for i in range(nfiles)}


# ---------------------------------------------------------------- filesystem semantics
# A filesystem state is an immutable, canonical value: (entries, files, handles)
#   entries: sorted ((path, k), ...)   k = -1 for a directory, else an index into files
#   files:   (bytes, ...)              shared by hard links
#   handles: sorted ((actor, k), ...)  files currently open in an unfinished write_file
EMPTY_FS = (((ROOT, -1),), (), ())


def _canonical(entries, files, handles):
    order = {}
    for k in [k for _, k in sorted(entries.items())] + [k for _, k in sorted(handles.items())]:
        if k >= 0:
            order.setdefault(k, len(order))
    return (tuple(sorted((p, order.get(k, -1)) for p, k in entries.items())),
            tuple(files[k] for k in order),
            tuple(sorted((a, order[k]) for a, k in handles.items())))


def _pwrite(old, offset, data):
    old = old.ljust(offset, b"\0")
    return old[:offset] + data + old[offset + len(data):]


def fs_apply(state, actor, op, phase=0):
    """Execute one server-side step. Returns (new_state, result)."""
    entries, files, handles = dict(state[0]), list(state[1]), dict(state[2])
    name, args = op[0], op[1:]
    path = args[0]

    def fail(code):
        return state, ("err", code, path)

    def done(value=None):
        return _canonical(entries, files, handles), ("ok", value)

    def parent_error(p):
        """The errno for a missing or non-directory ancestor, or None."""
        up = posixpath.dirname(p)
        if entries.get(up) == -1 or up == "/":
            return None
        while up not in entries:
            up = posixpath.dirname(up)
        return errno.ENOTDIR if entries[up] >= 0 else errno.ENOENT

    def children(p):
        return sorted(q[len(p) + 1:] for q in entries if posixpath.dirname(q) == p)

    if name == "write_file":
        data = args[1]
        half = len(data) // 2
        if phase == 0:
            if parent_error(path):
                return fail(parent_error(path))
            k = entries.get(path)
            if k == -1:
                return fail(errno.EISDIR)
            if k is None:
                k = entries[path] = len(files)
                files.append(b"")
            files[k] = b""
            handles[actor] = k
        elif phase == 1:
            files[handles[actor]] = _pwrite(files[handles[actor]], 0, data[:half])
        else:
            k = handles.pop(actor)
            files[k] = _pwrite(files[k], half, data[half:])
        return done()

    if name == "exists":
        return state, ("ok", path in entries)
    if parent_error(path):
        return fail(parent_error(path))
    if name == "rename" and parent_error(args[1]):      # Linux resolves both parents first
        return fail(parent_error(args[1]))
    kind = entries.get(path)

    if name == "mkdir":
        if kind is not None:
            return fail(errno.EEXIST)
        entries[path] = -1
        return done()
    if kind is None:
        return fail(errno.ENOENT)
    if name == "read_file":
        return fail(errno.EISDIR) if kind < 0 else (state, ("ok", files[kind]))
    if name == "listdir":
        return fail(errno.ENOTDIR) if kind >= 0 else (state, ("ok", children(path)))
    if name == "unlink":
        if kind < 0:
            return fail(errno.EISDIR)
        del entries[path]
        return done()
    if name == "rmdir":
        if kind >= 0:
            return fail(errno.ENOTDIR)
        if children(path):
            return fail(errno.ENOTEMPTY)
        del entries[path]
        return done()

    dst = args[1]
    if parent_error(dst):
        return fail(parent_error(dst))
    target = entries.get(dst)
    if name == "link":
        if target is not None:
            return fail(errno.EEXIST)
        if kind < 0:
            return fail(errno.EPERM)
        entries[dst] = kind
        return done()
    if name == "rename":
        if path == dst or (kind >= 0 and target == kind):
            return done()
        if kind < 0:
            if dst.startswith(path + "/"):
                return fail(errno.EINVAL)
            if target is not None and target >= 0:
                return fail(errno.ENOTDIR)
            if target is not None and children(dst):
                return fail(errno.ENOTEMPTY)
            for q in [q for q in entries if q.startswith(path + "/")]:
                entries[dst + q[len(path):]] = entries.pop(q)
        elif target == -1:
            return fail(errno.ENOTEMPTY if path.startswith(dst + "/") else errno.EISDIR)
        entries[dst] = entries.pop(path)
        return done()
    raise AssertionError(name)


def fs_close(state, actor):
    """Drop a killed attempt's open file. Data already written stays."""
    handles = {a: k for a, k in state[2] if a != actor}
    return _canonical(dict(state[0]), list(state[1]), handles)


def stored_bytes(state):
    """File data reachable under the root. Hard links to one file count once."""
    return sum(len(state[1][k]) for k in {k for _, k in state[0] if k >= 0})


# ---------------------------------------------------------------- running solution code
class _Suspend(BaseException):
    """The attempt is paused at a call whose result is not known yet, or was killed."""


def chain(digest, op):
    return hashlib.sha256(digest + repr(op).encode()).digest()


class FS:
    """The `fs` object handed to solutions. Replays known results, then suspends."""

    def __init__(self, results, readonly):
        self._results, self._readonly = results, readonly
        self._pos, self._pending, self._digest, self._swallowed = 0, None, b"", 0

    def _call(self, name, *args):
        if self._pending is not None:
            self._swallowed += 1
            if self._swallowed > 10000:
                sys.stderr.write("solution keeps calling fs after being killed "
                                 "(bare `except:` in a loop?)\n")
                sys.stderr.flush()
                os._exit(3)
            raise _Suspend()
        if self._readonly and name in MUTATING:
            raise PermissionError(errno.EPERM, "read_result has read-only access", args[0])
        op = (name,) + args
        if self._pos == len(self._results):
            self._pending = op
            raise _Suspend()
        self._digest = chain(self._digest, op)
        result = self._results[self._pos]
        self._pos += 1
        if result[0] == "err":
            raise OSError(result[1], os.strerror(result[1]), result[2])
        return list(result[1]) if isinstance(result[1], list) else result[1]

    @staticmethod
    def _path(p, allow_root=False):
        if not isinstance(p, str):
            raise TypeError(f"path must be str, not {type(p).__name__}")
        p = posixpath.normpath(p)
        if not (p.startswith(ROOT + "/") or (allow_root and p == ROOT)):
            raise PermissionError(errno.EACCES, "outside the job root", p)
        return p

    def mkdir(self, p):
        self._call("mkdir", self._path(p))

    def write_file(self, p, data):
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError(f"data must be bytes, not {type(data).__name__}")
        self._call("write_file", self._path(p), bytes(data))

    def read_file(self, p):
        return self._call("read_file", self._path(p, True))

    def link(self, src, dst):
        self._call("link", self._path(src), self._path(dst))

    def rename(self, src, dst):
        self._call("rename", self._path(src), self._path(dst))

    def unlink(self, p):
        self._call("unlink", self._path(p))

    def rmdir(self, p):
        self._call("rmdir", self._path(p))

    def listdir(self, p):
        return self._call("listdir", self._path(p, True))

    def exists(self, p):
        return self._call("exists", self._path(p, True))


def version_of(name):
    return int(name.split("@")[1])


def replay(code, attempt, nfiles, results):
    """Run a solution function from the start, feeding it known call results.

    attempt=None runs read_result. Every replay uses a fresh module, so attempts share no
    memory. Returns (kind, payload, digest): kind is "call", "return" or "raise", and
    digest identifies the calls already answered, which exposes nondeterministic code.
    """
    fs = FS(results, readonly=attempt is None)
    try:
        module = {"__name__": "solution"}
        exec(code, module)
        if attempt is None:
            out = ("return", module["read_result"](fs, ROOT))
        else:
            module["run_attempt"](fs, ROOT, version_of(attempt), attempt.split("@")[0],
                                  lambda: make_outputs(attempt, nfiles))
            out = ("return", None)
    except _Suspend:
        out = None
    except BaseException as e:
        out = ("raise", f"{type(e).__name__}: {e}")
    if fs._pending is not None:
        out = ("call", fs._pending)
    return out + (fs._digest,)


def check_policy(source):
    """Return a list of reasons the source is not allowed. Empty means allowed."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as e:
        return [f"does not parse: {e}"]
    bad = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "."]
        for n in names:
            if n.split(".")[0] not in ALLOWED_IMPORTS:
                bad.append(f"line {node.lineno}: import of {n!r}")
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            bad.append(f"line {node.lineno}: use of {node.id!r}")
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRIBUTES:
            bad.append(f"line {node.lineno}: attribute {node.attr!r}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") \
                and node.attr not in ("__init__", "__name__") \
                and not (isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")):
            bad.append(f"line {node.lineno}: private attribute {node.attr!r}")
    defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    bad += [f"{f} is not defined" for f in ("run_attempt", "read_result") if f not in defined]
    return bad


class LocalProgram:
    """Runs the solution in this process."""

    def __init__(self, source, nfiles):
        self.nfiles, self.code = nfiles, compile(source, "solution.py", "exec")

    def next(self, attempt, results):
        return replay(self.code, attempt, self.nfiles, results)


# ---------------------------------------------------------------- execution model
WAITING, RUNNING, DONE, KILLED = range(4)


class Violation(Exception):
    def __init__(self, kind, message):
        super().__init__(f"{kind}: {message}")
        self.kind = kind


class Model:
    """Transition system for one scenario.

    state = (fs id, actors, monitor, kills left, lost replies left)
    actor = (status, node, phase, must_see)
        node      id of the sequence of call results the attempt has received. Solutions are
                  deterministic, so this determines all of the attempt's local state.
        phase     progress inside write_file, or 1 while waiting to resend a call
        must_see  for a reader: the established version when the read began
    monitor = (outputs seen, established version)
        outputs seen         ((version, attempt whose output it is), ...)
        established version  highest one returned by a finished read or run_attempt, or 0
    """

    def __init__(self, program, groups, nfiles=2, kills=0, lost=0, baseline=None):
        self.program, self.groups, self.nfiles = program, groups, nfiles
        self.names = [n for g in groups for n in g]
        self.group_of = [i for i, g in enumerate(groups) for _ in g]
        self.solo = [len(groups[g]) == 1 for g in self.group_of]
        self.outputs = {n: make_outputs(n, nfiles) for n in self.names
                        if not n.startswith("reader")}
        self.fs_ids, self.fs_list = {EMPTY_FS: 0}, [EMPTY_FS]
        self.fs_memo, self.next_memo, self.read_memo = {}, {}, {}
        self.node_ids, self.nodes = {}, [((), b"")]     # node -> (results, digest)
        self.kills, self.lost = kills, lost
        self.trace = None
        self._baseline = {} if baseline is None else baseline

    # -- helpers
    def initial(self):
        return (0, ((WAITING, 0, 0, False),) * len(self.names), ((), 0),
                self.kills, self.lost)

    def _intern_fs(self, fs):
        i = self.fs_ids.setdefault(fs, len(self.fs_list))
        if i == len(self.fs_list):
            self.fs_list.append(fs)
        return i

    def _next(self, attempt, node):
        key = (attempt, node)
        if key not in self.next_memo:
            results, digest = self.nodes[node]
            kind, payload, seen = self.program.next(attempt, list(results))
            if seen != digest:
                raise Violation("contract", "solution is not deterministic")
            self.next_memo[key] = (kind, payload)
        return self.next_memo[key]

    def _child(self, node, op, result):
        frozen = ("ok", tuple(result[1])) if isinstance(result[1], list) else result
        key = (node, op, frozen)
        if key not in self.node_ids:
            results, digest = self.nodes[node]
            self.node_ids[key] = len(self.nodes)
            self.nodes.append((results + (result,), chain(digest, op)))
        return self.node_ids[key]

    def _attempt(self, i):
        return None if self.names[i].startswith("reader") else self.names[i]

    def pending(self, state, i):
        kind, payload = self._next(self._attempt(i), state[1][i][1])
        return payload if kind == "call" else None

    def classify(self, value):
        """Which attempt's complete output is this? None if nothing is published."""
        if value is None:
            return None
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            raise Violation("atomic", "read_result must return (version, files) or None")
        version, value = value
        for name, out in self.outputs.items():
            if value == out:
                if version != version_of(name):
                    raise Violation("atomic", f"output of {name} returned as version {version}")
                return name
        if not isinstance(value, dict):
            raise Violation("atomic", f"files is a {type(value).__name__}")
        parts = []
        for f in sorted(set(value) | {f"part_{i}.dat" for i in range(self.nfiles)}, key=str):
            owner = [n for n, o in self.outputs.items() if f in value and o.get(f) == value[f]]
            parts.append(f"{f}: " + ("missing" if f not in value else
                                     f"from {owner[0]}" if owner else "partial or corrupt"))
        raise Violation("atomic", "read_result is not one attempt's output (" + ", ".join(parts) + ")")

    def read_at(self, fs_id):
        """Result of an instantaneous read_result on a filesystem state."""
        if fs_id not in self.read_memo:
            try:
                node = 0
                for _ in range(MAX_CALLS + 1):
                    kind, payload = self._next(None, node)
                    if kind != "call":
                        break
                    node = self._child(node, payload,
                                       fs_apply(self.fs_list[fs_id], None, payload)[1])
                else:
                    raise Violation("progress", f"read_result made more than {MAX_CALLS} calls")
                if kind == "raise":
                    raise Violation("atomic", f"read_result raised {payload}")
                self.read_memo[fs_id] = self.classify(payload)
            except Violation as v:
                self.read_memo[fs_id] = v
        r = self.read_memo[fs_id]
        if isinstance(r, Violation):
            raise r
        return r

    @staticmethod
    def observe(monitor, name, established):
        """Check one finished read against a register whose version only increases.

        name is the attempt whose output was returned, or None. established is the version
        that was established when the read began. Returns the new monitor.
        """
        seen, highest = monitor
        version = version_of(name) if name else 0
        if version < established:
            raise Violation("rollback", (f"version {version}" if name else "None") +
                            f" returned after version {established} was established")
        if not name:
            return monitor
        first = dict(seen).get(version, name)
        if first != name:
            raise Violation("identity", f"version {version} changed from {first}'s output to {name}'s")
        return tuple(sorted({*seen, (version, name)})), max(highest, version)

    def baseline(self, name):
        """Bytes stored after an undisturbed attempt publishes this output in an empty root."""
        if name not in self._baseline:
            m = Model(self.program, [[name]], self.nfiles, baseline={name: float("inf")})
            s = m.initial()
            try:
                while s[1][0][0] != DONE:
                    s = m.step(s, ("step", 0))
                self._baseline[name] = stored_bytes(m.fs_list[s[0]])
            except Violation:
                self._baseline[name] = float("inf")     # reported by the scenario itself
        return self._baseline[name]

    # -- transitions
    def startable(self, state, i):
        return all(state[1][j][0] >= DONE for j in range(len(self.names))
                   if self.group_of[j] < self.group_of[i])

    def events(self, state):
        out = []
        last = len(self.groups) - 1
        for i, (status, _, _, _) in enumerate(state[1]):
            if status >= DONE or (status == WAITING and not self.startable(state, i)):
                continue
            out.append(("step", i))
            op = self.pending(state, i)
            if state[4] and op and op[0] in RESENDABLE:
                out.append(("lost", i))
            if state[3] and status == RUNNING and self.group_of[i] < last \
                    and self._attempt(i) is not None:
                out.append(("kill", i))
        return out

    def step(self, state, event):
        """Apply one event. Returns the new state or raises Violation."""
        what, i = event
        fs_id, actors, monitor, kills, lost = state
        status, node, phase, must_see = actors[i]

        def put(fs_id, actor, monitor):
            return (fs_id, actors[:i] + (actor,) + actors[i + 1:], monitor, kills, lost)

        if what == "kill":
            self._note(i, "KILLED")
            kills -= 1
            fs_id = self._intern_fs(fs_close(self.fs_list[fs_id], i))
            return put(fs_id, (KILLED, 0, 0, False), monitor)

        if status == WAITING:
            must_see = monitor[1]
        kind, op = self._next(self._attempt(i), node)
        if kind == "call":
            key = (fs_id, i if op[0] == "write_file" else None, op, phase if op[0] == "write_file" else 0)
            if key not in self.fs_memo:
                new, result = fs_apply(self.fs_list[fs_id], i, op, key[3])
                self.fs_memo[key] = (self._intern_fs(new), result)
            fs_id, result = self.fs_memo[key]
            self._note(i, describe(op, result, phase, what == "lost"))
            if what == "lost":
                lost -= 1
                phase = 1
            elif op[0] == "write_file" and phase < 2 and result[0] == "ok":
                phase += 1
            else:
                node, phase = self._child(node, op, result), 0
            seen = self.read_at(fs_id)
            monitor = self.observe(monitor, seen, monitor[1])
            if phase:
                return put(fs_id, (RUNNING, node, phase, must_see), monitor)
            kind, op = self._next(self._attempt(i), node)
            if kind == "call":
                if len(self.nodes[node][0]) >= MAX_CALLS:
                    raise Violation("progress", f"{self.names[i]} made more than {MAX_CALLS} calls")
                return put(fs_id, (RUNNING, node, 0, must_see), monitor)

        # the function has ended
        if kind == "raise":
            self._note(i, f"raised {op}")
            if self._attempt(i) is None:
                raise Violation("atomic", f"read_result raised {op}")
            raise Violation("progress", f"run_attempt of {self.names[i]} raised {op}")
        if self._attempt(i) is None:
            value = self.classify(op)
            self._note(i, f"read_result returned {value and value + chr(39) + 's output'}")
            monitor = self.observe(monitor, value, must_see)
        else:
            self._note(i, "run_attempt returned")
            version, now = version_of(self.names[i]), self.read_at(fs_id)
            if now is None or version_of(now) < version:
                raise Violation("truthful", f"{self.names[i]} returned but {now} is published")
            monitor = (monitor[0], max(monitor[1], version))
            newest = max(version_of(n) for n, a in zip(self.names, actors)
                         if n in self.outputs and (a[0] != WAITING or n == self.names[i]))
            if self.solo[i] and version_of(now) == newest:
                used, base = stored_bytes(self.fs_list[fs_id]), self.baseline(now)
                if used > base + STORAGE_SLACK:
                    raise Violation("cleanup", f"{used} bytes stored after a solo attempt; "
                                    f"publishing the same output undisturbed stores {base}")
        # local state no longer matters once finished, so drop it to merge states
        return put(fs_id, (DONE, 0, 0, False), monitor)

    def _note(self, i, text):
        if self.trace is not None:
            self.trace.append(f"{self.names[i]:>8}  {text}")


def describe(op, result, phase, lost):
    args = ", ".join(f"<{len(a)} bytes>" if isinstance(a, bytes) else a.replace(ROOT + "/", "")
                     for a in op[1:])
    if result[0] == "err":
        out = errno.errorcode[result[1]]
    elif op[0] == "write_file":
        out = ("created/truncated", "first half written", "complete")[phase]
    elif isinstance(result[1], bytes):
        out = f"<{len(result[1])} bytes>" if len(result[1]) > 40 else repr(result[1])
    else:
        out = "ok" if result[1] is None else repr(result[1])
    resend = " [resend]" if phase and op[0] != "write_file" else ""
    return f"{op[0]}({args}) -> {out}{resend}{' [REPLY LOST]' if lost else ''}"


# ---------------------------------------------------------------- single schedules
class Report:
    def __init__(self, violation, trace):
        self.violation, self.trace = violation, trace
        self.ok = violation is None

    def __str__(self):
        return "\n".join(self.trace + ["OK: no violation in this schedule" if self.ok
                                       else f"VIOLATION {self.violation}"])


def parse_schedule(model, text):
    """Yield events for schedule tokens. Needs the live state, so it is a coroutine."""
    state = yield
    for token in text.split():
        name, count = token, 1
        if token.endswith("*"):
            name, count = token[:-1], None
        elif "*" in token:
            name, count = token.split("*")[0], int(token.split("*")[1])
        what = {"!": "lost", "#": "kill"}.get(name[-1:], "step")
        name = name.rstrip("!#")
        if name not in model.names:
            raise ValueError(f"unknown attempt in token {token!r}")
        i = model.names.index(name)
        while count is None or count > 0:
            status = state[1][i][0]
            if status >= DONE:
                break       # solutions differ in length, so leftover steps are skipped
            if status == WAITING and not model.startable(state, i):
                raise ValueError(f"{token!r}: the previous group has not ended")
            op = model.pending(state, i)
            if what == "lost" and (op is None or op[0] not in RESENDABLE):
                raise ValueError(f"{token!r}: next call is {op and op[0]}, whose reply cannot be lost")
            state = yield (what, i)
            count = None if count is None else count - 1


def run_model(model, schedule, finish=True):
    model.trace, violation = [], None
    state = model.initial()
    try:
        parser = parse_schedule(model, schedule)
        next(parser)
        try:
            event = parser.send(state)
            while True:
                state = model.step(state, event)
                event = parser.send(state)
        except StopIteration:
            pass
        if finish:
            for i in range(len(model.names)):
                while state[1][i][0] < DONE:
                    state = model.step(state, ("step", i))
    except Violation as v:
        violation = v
    trace, model.trace = model.trace, None
    return Report(violation, trace)


def run_schedule(solution_path, groups, schedule="", nfiles=2):
    """Run solution_path under one schedule and return a Report."""
    names = [n for g in groups for n in g]
    attempts = [n for n in names if not n.startswith("reader")]
    if len(attempts) > MAX_ATTEMPTS or not 1 <= nfiles <= MAX_FILES or len({n.split('@')[0] for n in names}) < len(names):
        raise ValueError(f"at most {MAX_ATTEMPTS} attempts, {MAX_FILES} files, unique names")
    if any(not re.fullmatch(r"[a-z0-9]+@[1-9][0-9]*", n) for n in attempts):
        raise ValueError("attempts are written id@version, for example k7@1")
    with open(solution_path, encoding="utf-8") as f:
        source = f.read()
    problems = check_policy(source)
    if problems:
        return Report(Violation("contract", "; ".join(problems)), [])
    return run_model(Model(LocalProgram(source, nfiles), groups, nfiles, kills=99, lost=99), schedule)
