# Level 2: versioned publication

Input data can be corrected, so a job has versions 1, 2, 3 and so on. Attempts for old and new
versions overlap, old results must be deleted, and readers may be paused at any point. The exact task
is in [task/PROMPT.md](task/PROMPT.md). Level 1 is unchanged and remains the baseline.

```
python -m level2.grade level2/solutions/reference/link_version.py    # passes, 10 to 25 s
python -m level2.grade level2/solutions/wrong/w1_no_recheck.py       # ABA, prints the trace
python -m level2.validate                                            # about 2.5 minutes
python -m level2.make_eval F:/RL-eval-l2 4                           # isolated run folders
```

## The central hazard

Deleting `result.1` frees its name. A reader picks version 1 and pauses, version 2 is published and
version 1 is deleted, then a late attempt for version 1 recreates `result.1` with different bytes.
The reader returns bytes that contradict what earlier readers got for version 1. Re-checking the
newest version after reading fixes it, and so does never reusing a name (`empty_old.py`).

## Grading

The search, worker process and command line are Level 1's. The result is checked as a register whose
version only increases and whose first published output per version wins.

| Scenario | Attempts | Files | Kills | Lost replies | Interleavings |
|---|---|---|---|---|---|
| late writer | v1 and v2 overlapping, then v1 | 2 | up to 2 | up to 1 | all |
| reader | v1 and v2 overlapping + reader | 2 | up to 1 | up to 1 | all |
| same version | v1, v1 and v2 overlapping + reader | 1 | 0 | 0 | at most 3 preemptions |
| three writers | v1, v1 and v2 overlapping, then v2 | 1 | up to 1 | up to 1 | at most 2 preemptions |
| history | v1, v3, v2, v3 in turn | 1 | up to 2 | up to 1 | all |
| limits | 8 attempts, 8 versions, + reader | 4 | up to 7 | 0 | directed schedules |

Failure kinds: `atomic`, `rollback`, `identity` (one output per version), `truthful`, `progress`,
`cleanup`, `contract`.

## Limitations

Level 1's limitations apply. A pass means no violation within these bounds. Reads finish within the
call limit only because a job has at most 8 versions. Staging abandoned by a version newer than the
published one may remain, because its writer cannot be told apart from a paused one.
