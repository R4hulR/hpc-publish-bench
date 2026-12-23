"""Versioned, atomic publication of a job's output on a shared filesystem.

Layout, directly under root:
    v-<version>     published result: all output files packed into one immutable file
    t-<id>-<n>      private, unpublished n-th try of attempt <id>

An attempt writes a private file and publishes it with link(), so the first attempt to
publish a version wins and a published file is always complete. The result is the highest
version present.

Invariant: v-<k> is unlinked only after a higher version was seen published. The highest
version ever published is therefore always present, and its content has never changed. A
delayed attempt may re-create an old v-<k>, but only below the maximum, where it is ignored.
"""
import itertools
import json
import posixpath


def _pack(files):
    names = sorted(files)
    header = json.dumps([[name, len(files[name])] for name in names])
    return header.encode() + b"\n" + b"".join(bytes(files[name]) for name in names)


def _unpack(blob):
    header, _, body = blob.partition(b"\n")
    files, start = {}, 0
    for name, size in json.loads(header.decode()):
        files[name] = body[start:start + size]
        start += size
    return files


def _version(entry):
    """The version a directory entry publishes, or 0 for a private file."""
    return int(entry[2:]) if entry.startswith("v-") else 0


def _newest(entries):
    return max(map(_version, entries), default=0)


def _clean(fs, root, entries):
    """Remove everything in this listing except its newest published version.

    Private files of live attempts may go too, since they look just like abandoned ones.
    Their owners notice and try again.
    """
    newest = _newest(entries)
    for entry in entries:
        if _version(entry) != newest:
            try:
                fs.unlink(posixpath.join(root, entry))
            except FileNotFoundError:
                pass    # someone else removed it, or our own reply was lost


def run_attempt(fs, root, version, attempt_id, compute):
    entries = fs.listdir(root)
    if _newest(entries) < version:
        blob = _pack(compute())
        target = posixpath.join(root, f"v-{version}")
        # Every try uses a new name. Another attempt cleans up from a single listing, so it
        # can spoil at most one try, even if its unlink is resent: at most 8 tries in all.
        for n in itertools.count():
            private = posixpath.join(root, f"t-{attempt_id}-{n}")
            fs.write_file(private, blob)
            try:
                fs.link(private, target)
            except (FileExistsError, FileNotFoundError):
                pass    # ambiguous because replies can be lost; the listing decides
            entries = fs.listdir(root)
            if _newest(entries) >= version:
                break
    _clean(fs, root, entries)


def read_result(fs, root):
    newest = _newest(fs.listdir(root))
    while newest:
        try:
            blob = fs.read_file(posixpath.join(root, f"v-{newest}"))
        except FileNotFoundError:
            blob = None     # superseded since the listing
        # If this is still the newest version, it was never removed, so what we read cannot
        # be a different output re-created by a delayed attempt.
        latest = _newest(fs.listdir(root))
        if latest == newest and blob is not None:
            return newest, _unpack(blob)
        newest = latest
    return None
