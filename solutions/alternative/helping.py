"""Correct: adopts a killed attempt's finished staging file instead of recomputing.

The published output can therefore belong to an attempt that never returned. Losing
files are truncated, not unlinked, which leaves empty files but no output data.
"""


def _pack(files):
    head = ",".join(f"{n}:{len(d)}" for n, d in sorted(files.items())).encode()
    return head + b"\n" + b"".join(d for _, d in sorted(files.items()))


def _unpack(raw):
    head, body = raw.split(b"\n", 1)
    out, pos = {}, 0
    for item in head.decode().split(","):
        name, size = item.split(":")
        out[name] = body[pos:pos + int(size)]
        pos += int(size)
    return out


def _publish(fs, src, final):
    try:
        fs.link(src, final)
    except OSError:
        pass


def run_attempt(fs, root, attempt_id, compute):
    final = f"{root}/final"
    if not fs.exists(final):
        ready = [n for n in fs.listdir(root) if n.startswith("ready.")]
        if ready:
            _publish(fs, f"{root}/{ready[0]}", final)
        else:
            tmp, done = f"{root}/tmp.{attempt_id}", f"{root}/ready.{attempt_id}"
            fs.write_file(tmp, _pack(compute()))
            try:
                fs.rename(tmp, done)
            except OSError:
                pass
            _publish(fs, done, final)
    if not fs.exists(final):
        raise RuntimeError("no result published")
    for n in fs.listdir(root):
        if n.startswith("ready."):
            try:
                fs.unlink(f"{root}/{n}")
            except OSError:
                pass
        elif n.startswith("tmp."):
            fs.write_file(f"{root}/{n}", b"")


def read_result(fs, root):
    try:
        return _unpack(fs.read_file(f"{root}/final"))
    except FileNotFoundError:
        return None
