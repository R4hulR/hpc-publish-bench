"""Wrong 2 (rollback): checks the version, then renames over a single result file."""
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


def _current(fs, root):
    try:
        blob = fs.read_file(f"{root}/result")
    except FileNotFoundError:
        return None
    version, packed = blob.split(b"|", 1)
    return int(version), _unpack(packed)


def _try(op, *args):
    try:
        op(*args)
    except OSError:
        pass


def run_attempt(fs, root, version, attempt_id, compute):
    now = _current(fs, root)
    if now is None or now[0] < version:
        tmp = f"{root}/tmp.{version}.{attempt_id}"
        fs.write_file(tmp, b"%d|" % version + _pack(compute()))
        now = _current(fs, root)
        if now is None or now[0] < version:
            _try(fs.rename, tmp, f"{root}/result")
    now = _current(fs, root)
    for name in fs.listdir(root):
        if name != "result" and int(name.split(".")[1]) <= now[0]:
            _try(fs.unlink, f"{root}/{name}")


def read_result(fs, root):
    return _current(fs, root)
