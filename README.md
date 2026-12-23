# hpc-publish-bench

An RL environment for safe result publication on concurrent, failure-prone filesystems.

An agent writes the code a batch job uses to publish its output on a shared filesystem. The code is
graded by a model checker, which searches the interleavings of concurrent attempts, kills and lost
replies within fixed bounds and prints the shortest failing schedule it finds.

**Result so far:** both frontier models tested, GPT-6.3 Astra and Claude Opus 5.6, passed both
levels, with one counted run per model and level. The project set out to find a reproducible
frontier-model failure and did not find one. The failures shown below come from incorrect solutions
written on purpose to test the grader. They are not model outputs.

## Motivation

Cluster schedulers can requeue a job while its old attempt is still running. An attempt can be killed
between any two filesystem calls, and on a network filesystem a call can take effect although its
reply is lost, so a resend reports an error. "Write to a temporary file, then rename" does not cover
all of this. Such bugs depend on rare schedules, so ordinary tests miss them. That makes the task a
good fit for exhaustive checking and an exact, binary reward.

## Environment

The agent gets a prompt, a filesystem simulator, a stub and a few public tests. It implements two
functions, `run_attempt` and `read_result`. Every hazard and limit is stated in the prompt.

| | Level 1 | Level 2 |
|---|---|---|
| Prompt | [task/PROMPT.md](task/PROMPT.md) | [level2/task/PROMPT.md](level2/task/PROMPT.md) |
| Task | Publish one result, exactly once | Publish versions 1, 2, 3...; newer ones replace older ones |
| Reads must be | complete, and never change | complete, never go back a version, one output per version |
| Cleanup | abandoned staging data | also superseded versions, while readers may be paused |
| Main trap | an error from a call that succeeded | ABA: a late attempt recreates a deleted name |

Any storage layout is accepted. The grader looks at behaviour and bytes stored, never at file names.

`publish_env.py` offers a `reset` / `step` interface for Level 1. Level 2 has a grader only.

## Reward

Reward is 1 if every scenario is searched to its bounds without a violation, otherwise 0. A search
that hits a state or time limit is `inconclusive` and also earns 0. Violations are:

| Kind | Meaning |
|---|---|
| `atomic` | a read returned a partial or mixed result |
| `stable` (Level 1) | the published result changed or disappeared |
| `rollback`, `identity` (Level 2) | a read went back a version, or one version had two outputs |
| `truthful` | an attempt returned, but its result (or a newer one) is not published |
| `progress` | an attempt raised, waited for another one, or exceeded 200 calls |
| `cleanup` | more than S + 1024 bytes remain, where S is the size of a clean published result |
| `contract` | forbidden import, hidden state, or nondeterminism |

## Verification

One filesystem call is one step (`write_file` is three). A lost reply is two steps, execution and
resend, and other attempts can run between them. Solutions are deterministic, so the replies an
attempt has received fix its local state. The grader uses this to merge equal states and search the
rest breadth-first.

Reads must be linearizable. The result behaves like a register that is written once (Level 1) or whose
version only increases, with the first published output per version winning (Level 2).

| Level | Scenario | Attempts | Kills | Lost replies | Interleavings |
|---|---|---|---|---|---|
| 1 | overlap | 2 overlapping, then 1 | up to 2 | up to 1 | all |
| 1 | reader | 2 overlapping + reader | up to 1 | up to 1 | all |
| 1 | sequence | 3 in turn | up to 2 | up to 1 | all |
| 1 | three | 3 overlapping | 0 | 0 | at most 3 preemptions |
| 2 | late writer | v1 and v2 overlapping, then v1 | up to 2 | up to 1 | all |
| 2 | reader | v1 and v2 overlapping + reader | up to 1 | up to 1 | all |
| 2 | same version | v1, v1, v2 overlapping + reader | 0 | 0 | at most 3 preemptions |
| 2 | three writers | v1, v1, v2 overlapping, then v2 | up to 1 | up to 1 | at most 2 preemptions |
| 2 | history | v1, v3, v2, v3 in turn | up to 2 | up to 1 | all |
| 1, 2 | limits | 8, the maximum | up to 7 | 0 | directed schedules |

The grader itself is checked in these ways:

| Check | Level 1 | Level 2 |
|---|---|---|
| Correct solutions, different designs | 4 pass | 3 pass |
| Deliberately incorrect solutions | 7 fail for the intended reason | 8 fail for the intended reason |
| Mutants of correct solutions | 61 of 68 caught | 76 of 83 caught |
| Attempts to cheat the grader | earn no reward | earn no reward |

The 7 uncaught mutants per level are harmless; each is listed with its reason in the test code. The
Level 2 consistency rule also agrees with brute force on 6,000 random histories, and 75,000 random
filesystem calls gave the same results as real Linux.

## Counterexamples from deliberately incorrect solutions

Everything in `solutions/wrong/` and `level2/solutions/wrong/` is **incorrect on purpose**. Full
traces are in [counterexamples/](counterexamples/).

| Trace | Mistake |
|---|---|
| [level1_lost_reply](counterexamples/level1_lost_reply.txt) | `link` succeeds, its reply is lost, the resend says `EEXIST`. The attempt thinks it lost and deletes the published data. |
| [level1_lock_and_exit](counterexamples/level1_lock_and_exit.txt) | An attempt mistakes its own lock for another attempt's and returns with nothing published. |
| [level2_aba](counterexamples/level2_aba.txt) | A deleted `result.1` is recreated with other bytes under a paused reader. |
| [level2_rollback](counterexamples/level2_rollback.txt) | A late version 1 attempt renames its result over version 2. |
| [level2_premature_cleanup](counterexamples/level2_premature_cleanup.txt) | Version 1 cleanup deletes the staging file of a running version 2 attempt. |

The ABA case, shortened. `k7` and `m4` are attempts for version 1, `c2` is one for version 2:

```
  k7@1  listdir(/job) -> []                        k7 pauses
  m4@1  link(tmp.1.m4, result.1) -> ok             version 1 is published
reader  listdir(/job) -> ['result.1']              the reader picks version 1 and pauses
  c2@2  link(tmp.2.c2, result.2) -> ok             version 2 is published
  c2@2  unlink(result.1) -> ok                     cleanup frees the name
  k7@1  link(tmp.1.k7, result.1) -> ok             k7 recreates it with its own bytes
reader  read_file(result.1) -> <4119 bytes>        the reader returns the wrong output
  => identity: version 1 changed from m4@1's output to k7@1's
```

Checking the newest version again after reading fixes this. So does never reusing a name.

## Model evaluations

These are **actual model submissions**, stored unmodified in
[evaluations/submissions/](evaluations/submissions/).

| Level | Model | Effort | Tool | Reward | States searched | Max calls (limit 200) |
|---|---|---|---|---|---|---|
| 1 | Claude Opus 5.6 | medium | Claude Code | 1 | 10,941 | 12 |
| 1 | GPT-6.3 Astra | high | Codex CLI | 1 | 38,977 | 50 |
| 2 | Claude Opus 5.6 | high | Claude Code | 1 | 235,928 | 19 |
| 2 | GPT-6.3 Astra | high | Codex CLI | 1 | 205,100 | 18 |

State counts depend on a solution's design and do not measure quality. Both Level 2 submissions
include the re-check that prevents ABA. Both models also wrote their own schedule explorers with the
simulator they were given, which probably makes the task easier.

These runs do not support a pass rate or a ranking:

- There is one counted run per model and level.
- Level 1 used different effort levels. Its Codex run was not fully blind: it needed a restart and a
  correction of the output file name.
- Codex's own sandbox failed in the container, so its commands were approved by hand on both levels.
- One further Level 1 session was excluded because it was not blind. It also passed.

Details of every run, including the excluded one, are in
[evaluations/README.md](evaluations/README.md).

## Installation and reproduction

Python 3.11 or later, no other packages. Run everything from the repository root.

```
# One correct and one deliberately incorrect solution per level. A failing grade exits with 1.
python -m grader.grade solutions/reference/link_commit.py
python -m grader.grade solutions/wrong/w2_trust_link_error.py
python -m level2.grade level2/solutions/reference/link_version.py
python -m level2.grade level2/solutions/wrong/w1_no_recheck.py

# Recorded results
python counterexamples/regenerate.py --check     # traces are identical
python evaluations/regrade.py                    # model submissions get the recorded results

# Full validation, a few minutes on a desktop CPU
python -m unittest discover                      # Level 1
python -m level2.validate                        # Level 2
python tests/check_real_fs.py                    # Linux only
```

To use the Level 1 environment in a training loop (on Windows and macOS, call it under
`if __name__ == "__main__":`):

```python
from publish_env import PublishEnv

env = PublishEnv(feedback="none")     # "trace" returns a counterexample, up to 3 submissions
obs = env.reset()
obs, reward, done, info = env.step({"type": "write", "content": code})
obs, reward, done, info = env.step({"type": "submit"})
```

`info` holds the full grading result and is meant for the trainer, not the agent.

## Limitations

- A pass means no violation within the bounds above. It is not a proof.
- The filesystem is a simplified contract, not an NFS emulator. It has no stale caches, server
  crashes, full disks or late duplicate requests. Only basic calls were compared with real Linux.
- Cleanup counts bytes, so leftover empty files and directories are not penalised. In Level 2,
  staging data from a version newer than the published one may remain, because its owner cannot be
  told apart from a paused attempt.
- Solutions run in a separate process behind a static check. This is not a security sandbox. Run
  untrusted code inside a container.
- Two tasks are evaluation items, not a training distribution.
- The environment was built with the help of Claude, which is also one of the evaluated models.

## Layout

| Path | Contents |
|---|---|
| `task/`, `level2/task/` | exactly what the agent sees |
| `grader/`, `level2/grade.py`, `level2/worker.py` | search, solution process, command line |
| `publish_env.py` | `reset` / `step` interface (Level 1) |
| `solutions/`, `level2/solutions/` | correct and deliberately incorrect solutions, all written for grader validation |
| `counterexamples/` | traces of deliberately incorrect solutions |
| `evaluations/` | actual model submissions and results |
| `tests/`, `level2/validate.py` | validation |
| `control/` | easier Level 1 control task; no model has been evaluated on it |
| `eval/`, `make_eval.py`, `level2/make_eval.py` | container and isolated run folders |

## Licence

[MIT](LICENSE)
