"""Publish a job's result as a single, write-once file.

Layout under root:
    result      the published output: every file packed together. Never changed or removed.
    tmp-<id>    private staging file of attempt <id>.

link(tmp-<id>, result) is the commit point. It is atomic and fails if a result exists, so the
first attempt to commit wins. Staging files are removed only once a result exists: deleting the
file of an attempt that is still running is then harmless, since it can no longer win anyway.
"""
import json
import posixpath
import struct

RESULT = "result"
HEADER = struct.Struct(">I")


def _pack(files):
    names = sorted(files)
    index = json.dumps([[n, len(files[n])] for n in names]).encode()
    return b"".join([HEADER.pack(len(index)), index] + [bytes(files[n]) for n in names])


def _unpack(blob):
    (size,) = HEADER.unpack_from(blob)
    pos = HEADER.size + size
    files = {}
    for name, length in json.loads(blob[HEADER.size:pos].decode()):
        files[name] = blob[pos:pos + length]
        pos += length
    return files


def run_attempt(fs, root, attempt_id, compute):
    result = posixpath.join(root, RESULT)
    if not fs.exists(result):
        staged = posixpath.join(root, "tmp-" + attempt_id)
        fs.write_file(staged, _pack(compute()))
        try:
            fs.link(staged, result)
        except OSError:
            # Another attempt won (and may have removed our staging file), or our own link
            # took effect and its reply was lost. Either way a result must exist.
            if not fs.exists(result):
                raise

    for name in fs.listdir(root):
        if name != RESULT:
            try:
                fs.unlink(posixpath.join(root, name))
            except FileNotFoundError:
                pass  # removed by another attempt, or by our call whose reply was lost


def read_result(fs, root):
    try:
        blob = fs.read_file(posixpath.join(root, RESULT))
    except OSError:
        return None
    return _unpack(blob)
