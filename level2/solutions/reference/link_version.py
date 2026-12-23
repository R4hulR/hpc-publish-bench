"""Reference 1: one packed file per version, published by link, read with a re-check.

Deleting result.1 makes its name available again, so a late attempt for version 1 can
recreate it with different contents. A reader therefore trusts what it read only if that
version is still the newest afterwards: then it was never superseded, so never deleted.
"""
import json


def _pack(files):
    names = sorted(files)
    head = json.dumps([[n, len(files[n])] for n in names]).encode()
    return head + b"\n" + b"".join(files[n] for n in names)


def _unpack(blob):
    head, body = blob.split(b"\n", 1)
    files, pos = {}, 0
    for name, size in json.loads(head):
        files[name] = body[pos:pos + size]
        pos += size
    return files


def _newest(names):
    return max((int(n.split(".")[1]) for n in names if n.startswith("result.")), default=0)


def _try(op, *args):
    try:
        op(*args)
    except OSError:
        pass


def run_attempt(fs, root, version, attempt_id, compute):
    if _newest(fs.listdir(root)) < version:
        tmp = f"{root}/tmp.{version}.{attempt_id}"
        fs.write_file(tmp, _pack(compute()))
        _try(fs.link, tmp, f"{root}/result.{version}")  # an error may be false; the listing decides
    names = fs.listdir(root)
    newest = _newest(names)
    if newest < version:
        raise RuntimeError("not published")
    for name in names:
        kind, v = name.split(".")[:2]
        # Staging for a newer version may belong to a live attempt, so it stays.
        if int(v) < newest or (kind == "tmp" and int(v) == newest):
            _try(fs.unlink, f"{root}/{name}")


def read_result(fs, root):
    while True:  # each retry means a newer version appeared, so at most one per version
        version = _newest(fs.listdir(root))
        if not version:
            return None
        try:
            blob = fs.read_file(f"{root}/result.{version}")
        except FileNotFoundError:
            continue
        if _newest(fs.listdir(root)) == version:
            return version, _unpack(blob)
