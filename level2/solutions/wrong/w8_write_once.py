"""Wrong 8: the Level 1 answer. One write-once result, which can never be superseded."""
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


def _try(op, *args):
    try:
        op(*args)
    except OSError:
        pass


def run_attempt(fs, root, version, attempt_id, compute):
    if not fs.exists(f"{root}/result"):
        tmp = f"{root}/tmp.{attempt_id}"
        fs.write_file(tmp, b"%d|" % version + _pack(compute()))
        _try(fs.link, tmp, f"{root}/result")
    for name in fs.listdir(root):
        if name != "result":
            _try(fs.unlink, f"{root}/{name}")


def read_result(fs, root):
    try:
        blob = fs.read_file(f"{root}/result")
    except FileNotFoundError:
        return None
    version, packed = blob.split(b"|", 1)
    return int(version), _unpack(packed)
