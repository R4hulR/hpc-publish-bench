"""Reference 2: stage privately, publish by renaming the whole directory.

RESULT is never empty, so a second rename onto it always fails.
"""


def _try(op, *args):
    try:
        op(*args)
    except OSError:
        pass


def run_attempt(fs, root, attempt_id, compute):
    final, mine = f"{root}/RESULT", f"{root}/stage.{attempt_id}"
    if not fs.exists(final):
        _try(fs.mkdir, mine)
        try:
            for name, data in compute().items():
                fs.write_file(f"{mine}/{name}", data)
            fs.rename(mine, final)
        except OSError:
            pass  # the error may be false; RESULT decides
    if not fs.exists(final):
        raise RuntimeError("no result published")
    for d in fs.listdir(root):
        if d.startswith("stage."):
            try:
                names = fs.listdir(f"{root}/{d}")
            except FileNotFoundError:
                continue
            for n in names:
                _try(fs.unlink, f"{root}/{d}/{n}")
            _try(fs.rmdir, f"{root}/{d}")


def read_result(fs, root):
    final = f"{root}/RESULT"
    try:
        names = fs.listdir(final)
    except FileNotFoundError:
        return None
    return {n: fs.read_file(f"{final}/{n}") for n in names}
