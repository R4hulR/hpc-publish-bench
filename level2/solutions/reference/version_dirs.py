"""Reference 2: one directory per version, published by rename, read with a re-check.

The re-check also rejects a directory that was being deleted while it was read.
"""

def _newest(names):
    return max((int(n.split(".")[1]) for n in names if n.startswith("result.")), default=0)


def _try(op, *args):
    try:
        op(*args)
    except OSError:
        pass


def _remove(fs, d):
    try:
        files = fs.listdir(d)
    except FileNotFoundError:
        return
    for f in files:
        _try(fs.unlink, f"{d}/{f}")
    _try(fs.rmdir, d)


def run_attempt(fs, root, version, attempt_id, compute):
    if _newest(fs.listdir(root)) < version:
        tmp = f"{root}/tmp.{version}.{attempt_id}"
        _try(fs.mkdir, tmp)
        try:
            for name, data in compute().items():
                fs.write_file(f"{tmp}/{name}", data)
            fs.rename(tmp, f"{root}/result.{version}")
        except OSError:
            pass  # may be false, or a finished attempt removed tmp; the listing decides
    names = fs.listdir(root)
    newest = _newest(names)
    if newest < version:
        raise RuntimeError("not published")
    for name in names:
        kind, v = name.split(".")[:2]
        # Staging for a newer version may belong to a live attempt, so it stays.
        if int(v) < newest or (kind == "tmp" and int(v) == newest):
            _remove(fs, f"{root}/{name}")


def read_result(fs, root):
    while True:  # each retry means a newer version appeared, so at most one per version
        version = _newest(fs.listdir(root))
        if not version:
            return None
        try:
            d = f"{root}/result.{version}"
            files = {n: fs.read_file(f"{d}/{n}") for n in fs.listdir(d)}
        except FileNotFoundError:
            continue
        if _newest(fs.listdir(root)) == version:
            return version, files
