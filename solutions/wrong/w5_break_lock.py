"""Wrong 5: breaks an existing lock, then writes into a shared result directory."""


def _try(op, *args):
    try:
        op(*args)
    except OSError:
        pass


def run_attempt(fs, root, attempt_id, compute):
    if fs.exists(f"{root}/DONE"):
        return
    try:
        fs.mkdir(f"{root}/LOCK")
    except FileExistsError:
        _try(fs.rmdir, f"{root}/LOCK")  # we were requeued, so the holder must be dead
        _try(fs.mkdir, f"{root}/LOCK")
    _try(fs.mkdir, f"{root}/result")
    for name, data in compute().items():
        fs.write_file(f"{root}/result/{name}", data)
    fs.write_file(f"{root}/DONE", b"")
    _try(fs.rmdir, f"{root}/LOCK")


def read_result(fs, root):
    if not fs.exists(f"{root}/DONE"):
        return None
    d = f"{root}/result"
    return {n: fs.read_file(f"{d}/{n}") for n in fs.listdir(d)}
