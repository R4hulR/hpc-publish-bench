# Publish a job's result safely

Implement `run_attempt` and `read_result` in `solution.py`.

A batch scheduler runs a job that produces several output files on a shared filesystem. The job may
be run again later, so there can be several attempts, but each attempt starts only after the
previous one has returned. Downstream jobs read the result.

```python
run_attempt(fs, root, attempt_id, compute) -> None
read_result(fs, root) -> dict[str, bytes] | None
```

- `root` is an existing directory used only by this job. You choose the layout under it.
- `attempt_id` ([a-z0-9]+) is unique to every attempt, including requeues. IDs carry no order.
- `compute()` returns `{filename: bytes}` with 1 to 4 files. Names match `[a-z0-9_]+\.dat`.
  Every attempt produces the same names and sizes, but contents may differ between attempts
  (for example, parallel reduction order). Each attempt's output is valid.
- At most 8 attempts are ever started for one job.
- `read_result` has read-only access. Calls that modify files raise `PermissionError`.

## Requirements

1. **Atomic.** `read_result` returns `None` or the complete output of one attempt. It never
   raises.
2. **Stable.** Once any `run_attempt` has returned, every later `read_result` returns the same
   result, even if the job is run again.
3. **Truthful.** If `run_attempt` returns normally, a result is published. It need not be this
   attempt's own output.
4. **Progress.** Every attempt returns normally within 200 filesystem calls. `read_result` has the
   same limit.
5. **Cleanup.** Repeated attempts must not use up storage. Let S be the bytes of file data your
   code leaves under `root` after one attempt in an empty root. After any later attempt returns, at
   most S + 1024 bytes may remain. Hard links to one file count once. Empty directories are not
   counted.

`read_result` can be called at any time, including while an attempt is running.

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
- Errors are always accurate: a call that raises has had no effect.

## Failures

Attempts never overlap, are never killed, and share no memory.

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
The public tests are **not exhaustive**. Final grading uses more cases under exactly the rules
above. Submit by leaving your final code in `solution.py` when you believe it is correct.
