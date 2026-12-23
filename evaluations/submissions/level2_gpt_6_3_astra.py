import json
from posixpath import join


def _pack(files):
    # A single inode holds the whole result. Only the header is text.
    header = [(name, len(data)) for name, data in files.items()]
    return b"".join([json.dumps(header).encode(), b"\n", *files.values()])


def _unpack(blob):
    end = blob.index(b"\n")
    offset = end + 1
    files = {}
    for name, size in json.loads(blob[:end]):
        files[name] = blob[offset:offset + size]
        offset += size
    return files


def _version(name):
    # Hex avoids the decimal conversion limit for large version numbers.
    return int(name.partition(".")[0], 16)


def _latest(entries):
    # Published names are bare version numbers. Staging names are version.id.
    return max((_version(name) for name in entries if "." not in name), default=0)


def run_attempt(fs, root, version, attempt_id, compute):
    staging = join(root, f"{version:x}.{attempt_id}")
    fs.write_file(staging, _pack(compute()))
    try:
        fs.link(staging, join(root, f"{version:x}"))
    except (FileExistsError, FileNotFoundError):
        # Either this version was linked already (possibly by our first
        # request), or cleanup observed this version or newer and removed
        # our staging name. Both suffice even if that publication is now old.
        pass

    entries = fs.listdir(root)
    latest = _latest(entries)
    for name in entries:
        # The maximum can only increase. Never discard staging files for
        # versions above it, since their owners may still need to publish.
        if name != f"{latest:x}" and _version(name) <= latest:
            try:
                fs.unlink(join(root, name))
            except FileNotFoundError:
                pass  # Concurrent cleanup or a lost reply.


def read_result(fs, root):
    while True:
        version = _latest(fs.listdir(root))
        if not version:
            return None
        try:
            blob = fs.read_file(join(root, f"{version:x}"))
        except FileNotFoundError:
            continue

        # A delayed link can recreate an obsolete name with different data.
        # While a version is maximal its link cannot be removed or replaced.
        # Each retry implies a strictly newer maximum (at most 8 attempts).
        if _latest(fs.listdir(root)) == version:
            return version, _unpack(blob)
