import errno
from posixpath import join


def _cleanup(fs, root):
    # Only run after publication. No staging directory can ever replace
    # the nonempty result, even if its writer resumes during cleanup.
    for entry in fs.listdir(root):
        if not entry.startswith("stage-"):
            continue
        stage = join(root, entry)
        try:
            for name in fs.listdir(stage):
                try:
                    fs.unlink(join(stage, name))
                except FileNotFoundError:
                    pass  # Another cleaner or a replayed unlink.
            fs.rmdir(stage)
        except OSError as error:
            # A cleaner may have removed the directory, or its writer may
            # have added another file since listdir.
            if error.errno not in (errno.ENOENT, errno.ENOTEMPTY):
                raise


def run_attempt(fs, root, attempt_id, compute):
    result = join(root, "result")
    if not fs.exists(result):
        stage = join(root, "stage-" + attempt_id)
        try:
            fs.mkdir(stage)
        except FileExistsError:
            pass  # Only this attempt can create it, so mkdir was replayed.

        outputs = compute()
        try:
            for name, data in sorted(outputs.items()):
                fs.write_file(join(stage, name), data)
            # The first rename installs a complete, nonempty directory.
            # It stays nonempty forever, so subsequent renames must fail.
            fs.rename(stage, result)
        except OSError:
            # We may have lost the rename reply, lost the race, or had
            # our staging directory removed by a post-publication cleaner.
            if not fs.exists(result):
                raise

    _cleanup(fs, root)


def read_result(fs, root):
    result = join(root, "result")
    try:
        names = fs.listdir(result)
    except FileNotFoundError:
        return None
    return {name: fs.read_file(join(result, name)) for name in names}
