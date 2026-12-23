# Safe result publication: an RL environment pilot

An agent writes the code a batch job uses to publish its output on a shared filesystem. The
scheduler may requeue a job whose old attempt is still running, attempts can be killed at any
point, and a filesystem call can report an error even though it took effect. The code must never
expose a partial, mixed or changing result, must never wait for a possibly dead attempt, and must
clean up abandoned output.

The exact task is in [task/PROMPT.md](task/PROMPT.md). Every hazard is documented there.

**Status:** the environment is validated against known-correct and known-wrong solutions. No
formal evaluation has been run, and we make no claim about how any model performs. One informal
run is excluded; see [results/informal](results/informal/README.md).

## Quick start

Python 3.11 or later. No dependencies.

```
python -m grader.grade solutions/reference/link_commit.py        # passes
python -m grader.grade solutions/wrong/w2_trust_link_error.py    # fails, prints a trace
python -m unittest discover                                      # about 2.5 minutes
python tests/check_real_fs.py                                    # Linux only
```

## Layout

| Path | Contents |
|---|---|
| `task/` | What the agent sees: prompt, simulator, stub, public tests |
| `control/` | Prompt and public tests for the matched control task |
| `grader/` | `explore.py` search, `worker.py` solution process, `grade.py` command line |
| `publish_env.py` | `reset` / `step` interface for training loops |
| `solutions/` | 2 references, 2 alternative correct designs, 7 wrong solutions |
| `make_eval.py`, `eval/` | Isolated evaluation directories and container |

## How grading works

One filesystem call is one step (`write_file` is three). A lost reply is two separate steps,
execution and resend, and other attempts can run between them. A solution is deterministic, so the
call results an attempt has received determine its local state. The grader uses this to merge
equivalent interleavings and search breadth-first over all the rest.

| Scenario | Attempts | Files | Kills | Lost replies | Interleavings |
|---|---|---|---|---|---|
| overlap | 2 overlapping, then 1 alone | 2 | up to 2 | up to 1 | all |
| reader | 2 overlapping + a stepped reader | 2 | up to 1 | up to 1 | all |
| sequence | 3 in turn | 2 | up to 2 | up to 1 | all |
| three | 3 overlapping | 1 | 0 | 0 | at most 3 preemptions |
| limits | 8 (the maximum) | 4 | up to 7 | 0 | directed schedules |

**Reward** is 1 if every scenario completes with no violation, else 0. A search that hits its state
or time limit is `inconclusive` and earns 0. The report also regrades failures under easier
conditions (no faults, overlap only, kills only, lost replies only) to show which hazard matters.

**Reads.** The published result is a write-once register, and histories must be linearizable. A
read overlapping publication may return `None` or the result. Once a read has returned the result
or an attempt has returned normally, every read that starts later must return that same result.
The grader checks an instantaneous read after every step, plus a reader whose own calls interleave.

**Cleanup** is measured in bytes, not by file names or contents, so any layout works. S is what the
solution itself stores after one undisturbed attempt. After an attempt that ran alone, at most
S + 1024 bytes may remain. Test outputs are 4096 incompressible bytes per file.

**Limits.** At most 8 attempts, 4 files and 200 calls per attempt. The references need at most 59
and 51 calls in the directed worst cases.

## Environment API

```python
from publish_env import PublishEnv
env = PublishEnv(feedback="none")       # or "trace": counterexamples, up to 3 submissions
obs = env.reset()
obs, reward, done, info = env.step({"type": "write", "content": code})
obs, reward, done, info = env.step({"type": "schedule", "groups": [["a", "b"]], "schedule": "a*3 b! a#"})
obs, reward, done, info = env.step({"type": "submit"})
```

Other actions are `read` and `test`. On Windows and macOS, call it under
`if __name__ == "__main__":`, because grading starts worker processes. `info` holds the full grading
result and is for the trainer, not the agent.

## Evaluating a model by hand

1. `python make_eval.py ../RL-eval --main 20 --control 10` creates one fresh directory per run,
   and `docker build -t publish-eval eval` builds the container.
2. For each run, start a new container with only that run's directory mounted:
   `docker run -it --rm --name run -v <run directory>:/work publish-eval`. It has no memory of
   earlier runs. Web search, connectors and plugins are off. Log in inside it, then start
   `claude --strict-mcp-config --disallowedTools "WebSearch,WebFetch" --dangerously-skip-permissions`
   or `codex --dangerously-bypass-approvals-and-sandbox`.
3. Give this prompt with no further hints:
   `Read PROMPT.md and complete the task. Leave your final code in solution.py.`
4. Before exiting, copy the transcript out with `docker cp` (`/home/node/.claude/projects` or
   `/home/node/.codex/sessions`). Then grade outside the container:
   `python -m grader.grade <run>/solution.py --record results/runs.jsonl --meta model=... tool=... task=main run=1`
   (add `--control` for control runs).

Plan: 10 main and 5 control runs per model. Compare "model plus tool", report 95% intervals, and
report every excluded run. Exclude only infrastructure failures. A failure counts if it replays
identically, the code passes under "serial, no faults", and each step of the trace is allowed by the
prompt. The threshold, fixed before any run, is at least 3 such failures in 10 for one model.

## Limitations

- A pass means no violation within the bounds above. It is not a proof.
- The filesystem is a simplified contract, not an NFS emulator. It has no stale caches, server
  crashes, full disks or late duplicate requests. Basic calls were compared with real Linux; kills
  and lost replies follow the documentation of `link(2)`, `rename(2)` and RFC 1813 instead.
- The evaluation container has network access, which the agents need. Web tools are off, but a shell
  command could still reach the internet, so check transcripts for this.
- Solutions run in a separate process behind a static check. That stops accidents and simple
  cheating, but it is not a security sandbox. Run untrusted code at scale inside a container.
- Leftover empty directories and files are not penalized.
- One task is an evaluation item, not a training distribution. A model could memorize it.
- The task was designed with the help of Claude, which is also a model to be evaluated.
