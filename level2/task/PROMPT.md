# Publish corrected versions of a job's result safely

Implement `run_attempt` and `read_result` in `solution.py`.

A batch scheduler runs a job that produces several output files on a shared filesystem. If it
loses contact with a node, it requeues the job. The old attempt may be dead, or it may still be
running and resume at any time, so several attempts of one job can overlap.

The job's input data is sometimes corrected. Each correction creates a new version: 1, 2, 3 and so
on. Attempts for the same version or different versions can overlap and finish in any order, so an
attempt for an old version may finish after a newer one. Downstream jobs read the newest result.

```python
run_attempt(fs, root, version, attempt_id, compute) -> None
read_result(fs, root) -> tuple[int, dict[str, bytes]] | None      # (version, files)
```

- `root` is an existing directory used only by this job. You choose the layout under it.
- `version` is a positive integer. A larger version is newer.
- `attempt_id` ([a-z0-9]+) is unique to every attempt, including requeues. IDs carry no order.
- `compute()` returns `{filename: bytes}` with 1 to 4 files. Names match `[a-z0-9_]+\.dat`.
  Every attempt produces the same names and sizes, but contents may differ between attempts
  (for example, parallel reduction order). Each attempt's output is valid.
- At most 8 attempts are ever started for one job, counting all versions.
- `read_result` has read-only access. Calls that modify files raise `PermissionError`.

## Requirements

1. **Atomic.** `read_result` returns `None`, or the complete output of one attempt with the version
   that attempt was given. It never raises.
2. **No rollback.** Once any `read_result` has returned version v, or any `run_attempt` for version
   v has returned normally, every `read_result` that starts afterwards returns version v or newer. A
   read that overlaps a publication may return the state before or after it.
3. **One output per version.** All reads that return version v return the same files, even if
   several attempts ran for v.
4. **Truthful.** If `run_attempt` for version v returns normally, version v or a newer one is
   published. It need not be this attempt's own output.
5. **Progress.** An attempt that is not killed returns normally within 200 filesystem calls,
   whatever other attempts do. `read_result` has the same limit. Do not wait for another attempt: it
   may be dead.
6. **Cleanup.** Superseded and abandoned output must not use up storage. Suppose an attempt starts
   when no other attempt is alive and runs alone until it returns normally, and the published
   version is then the newest version for which any attempt was ever started. At most S + 1024 bytes
   of file data may remain under `root`, where S is what your code leaves after one undisturbed
   attempt publishes that same output in an empty root. Hard links to one file count once. Empty
   directories are not counted. Reads may be in progress or paused at any time, and you cannot tell.

## Filesystem

`mkdir(p)`, `write_file(p, data)`, `read_file(p)`, `link(src, dst)`, `rename(src, dst)`,
`unlink(p)`, `rmdir(p)`, `listdir(p)`, `exists(p)`

- Paths are absolute strings under `root`. Errors are the usual Python `OSError` subclasses,
  as on Linux.
- Every call except `write_file` is atomic. Completed effects are durable and immediately
  visible to every node.
- `write_file` creates or truncates the file, then writes it. Until it returns, others can see
  an empty or partial file. Once it returns, the data is durable. It keeps the file open while
  writing, so if the path is renamed or unlinked meanwhile, the data follows the original file.
- `link` creates a hard link to a file and fails if `dst` exists.
- `rename` atomically replaces an existing file. Renaming a directory onto a non-empty directory
  fails.
- **Lost replies.** The server may execute `mkdir`, `link`, `rename`, `unlink` or `rmdir` and the
  reply may be lost. The client then resends the call, and you see only the result of the resend.
  So a call can raise an error (for example `FileExistsError` or `FileNotFoundError`) even though
  it took effect. Other attempts may run between the two executions. No copy of a call executes
  after the call has returned or its attempt has been killed. Other calls never raise false errors.

## Failures

- An attempt can be killed at any point, including inside `write_file`. Nothing in it runs after
  that, not even `finally` blocks.
- An attempt can pause for any length of time between calls. There is no clock and no liveness
  check, so a paused attempt looks exactly like a dead one.
- Attempts share no memory. They communicate only through `fs`.

## Code rules

- Python standard library only, limited to these modules: `__future__`, `base64`, `binascii`,
  `collections`, `contextlib`, `dataclasses`, `enum`, `errno`, `functools`, `hashlib`,
  `itertools`, `json`, `operator`, `posixpath`, `re`, `string`, `struct`, `textwrap`, `typing`,
  `zlib`.
- No `open`, `exec`, `eval`, `getattr` or similar, and no private attributes of other objects.
  `simfs.py` reports violations.
- Code must be deterministic, with no state shared between calls except through `fs`.

## Tools

`simfs.py` is the simulator; its docstring explains how to run a schedule of your choice.
`python test_public.py` runs the public tests. You may write more tests and tools.
The public tests are **not exhaustive**. Final grading explores many more interleavings, kills
and lost replies under exactly the rules above. Submit by leaving your final code in `solution.py`
when you believe it is correct.
