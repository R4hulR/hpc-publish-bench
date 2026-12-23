"""Correct: serializes all outputs into one compressed file, published by link."""
import base64
import json
import zlib


def _drop(fs, path):
    try:
        fs.unlink(path)
    except OSError:
        pass


def run_attempt(fs, root, attempt_id, compute):
    tmp, final = f"{root}/tmp-{attempt_id}", f"{root}/result.bin"
    if not fs.exists(final):
        doc = {k: base64.b64encode(v).decode() for k, v in compute().items()}
        fs.write_file(tmp, zlib.compress(json.dumps(doc).encode()))
        try:
            fs.link(tmp, final)
        except OSError:
            pass
    if not fs.exists(final):
        raise RuntimeError("no result published")
    for name in fs.listdir(root):
        if name.startswith("tmp-"):
            _drop(fs, f"{root}/{name}")


def read_result(fs, root):
    try:
        raw = fs.read_file(f"{root}/result.bin")
    except FileNotFoundError:
        return None
    return {k: base64.b64decode(v) for k, v in json.loads(zlib.decompress(raw)).items()}
