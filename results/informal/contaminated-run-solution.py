"""Publish a job's result by hard-linking one fully written file into place.

Layout under root:
    result      the published result. Created once by link(), never modified or removed.
    tmp.<id>    one attempt's packed output, private to that attempt until it is linked.

All output files are packed into one file, so a single atomic link() publishes everything
and the first link wins. Temporary files are removed only once `result` exists, so an
attempt whose temporary file disappears knows that a result has been published.
"""
import json
import struct

_HEADER_SIZE = struct.Struct(">Q")


def _result_path(root):
    return root + "/result"


def _pack(files):
    names = sorted(files)
    header = json.dumps([[name, len(files[name])] for name in names]).encode()
    return b"".join([_HEADER_SIZE.pack(len(header)), header] + [files[name] for name in names])


def _unpack(blob):
    (header_size,) = _HEADER_SIZE.unpack_from(blob)
    pos = _HEADER_SIZE.size + header_size
    files = {}
    for name, size in json.loads(blob[_HEADER_SIZE.size:pos].decode()):
        files[name] = blob[pos:pos + size]
        pos += size
    return files


def _remove_temporaries(fs, root):
    """Remove every attempt's temporary file. Call only once a result is published."""
    for name in fs.listdir(root):
        if name.startswith("tmp."):
            try:
                fs.unlink(root + "/" + name)
            except FileNotFoundError:
                pass  # removed by another attempt, or by our own call whose reply was lost


def run_attempt(fs, root, attempt_id, compute):
    result = _result_path(root)
    if not fs.exists(result):
        tmp = root + "/tmp." + attempt_id
        fs.write_file(tmp, _pack(compute()))
        try:
            fs.link(tmp, result)
        except (FileExistsError, FileNotFoundError):
            # Another attempt won (and may have removed our tmp), or our own link took
            # effect and its reply was lost. The error cannot tell which.
            pass
        # So judge success by the filesystem, never by link's reply.
        if not fs.exists(result):
            raise RuntimeError("result was not published")
    # Also runs when we lost or had nothing to do: earlier attempts may have died here.
    _remove_temporaries(fs, root)


def read_result(fs, root):
    try:
        blob = fs.read_file(_result_path(root))
    except FileNotFoundError:
        return None
    return _unpack(blob)
