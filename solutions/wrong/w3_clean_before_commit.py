"""Wrong 3: removes 'abandoned' staging directories before publishing."""


def _try(op, *args):
    try:
        op(*args)
    except OSError:
        pass


def _winner(fs, root):
    try:
        return fs.read_file(f"{root}/COMMIT").decode()
    except FileNotFoundError:
        return None


def run_attempt(fs, root, attempt_id, compute):
    mine = f"{root}/stage.{attempt_id}"
    if _winner(fs, root) is None:
        for d in fs.listdir(root):
            for n in fs.listdir(f"{root}/{d}") if d.startswith("stage.") else []:
                _try(fs.unlink, f"{root}/{d}/{n}")
            _try(fs.rmdir, f"{root}/{d}")
        _try(fs.mkdir, mine)
        try:
            for name, data in compute().items():
                fs.write_file(f"{mine}/{name}", data)
            fs.write_file(f"{mine}/.id", attempt_id.encode())
            fs.link(f"{mine}/.id", f"{root}/COMMIT")
        except OSError:
            pass  # the error may be false; COMMIT decides
    winner = _winner(fs, root)
    if winner is None:
        raise RuntimeError("no result published")
    for d in fs.listdir(root):
        if d.startswith("stage.") and d != f"stage.{winner}":
            try:
                names = fs.listdir(f"{root}/{d}")
            except FileNotFoundError:
                continue
            for n in names:
                _try(fs.unlink, f"{root}/{d}/{n}")
            _try(fs.rmdir, f"{root}/{d}")


def read_result(fs, root):
    winner = _winner(fs, root)
    if winner is None:
        return None
    d = f"{root}/stage.{winner}"
    return {n: fs.read_file(f"{d}/{n}") for n in fs.listdir(d) if n != ".id"}
