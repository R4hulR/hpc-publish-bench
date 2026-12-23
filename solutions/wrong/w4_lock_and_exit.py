"""Wrong 4: takes a lock directory; if it is taken, assumes the holder will finish."""


def run_attempt(fs, root, attempt_id, compute):
    if fs.exists(f"{root}/DONE"):
        return
    try:
        fs.mkdir(f"{root}/LOCK")
    except FileExistsError:
        return  # another attempt is handling this job
    fs.mkdir(f"{root}/result")
    for name, data in compute().items():
        fs.write_file(f"{root}/result/{name}", data)
    fs.write_file(f"{root}/DONE", b"")
    fs.rmdir(f"{root}/LOCK")


def read_result(fs, root):
    if not fs.exists(f"{root}/DONE"):
        return None
    d = f"{root}/result"
    return {n: fs.read_file(f"{d}/{n}") for n in fs.listdir(d)}
