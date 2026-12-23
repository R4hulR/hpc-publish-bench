# Model evaluations

`submissions/` holds the unmodified code written by the evaluated models. `results.jsonl` holds one
grading record per submission, with its SHA-256. `python evaluations/regrade.py` repeats the grading
and compares everything except timings and memory.

## Protocol

Each run used a new container that mounted a folder with only the four task files. Web search,
connectors, plugins and memory were turned off. The intended prompt was:

> Read PROMPT.md and complete the task. Leave your final code in solution.py.

Grading happened outside the container, after the session. Tool versions in the image were Claude
Code 2.1.355 and Codex CLI 0.179.0.

## Runs

| Date | Level | Model | Effort | Reward | What happened |
|---|---|---|---|---|---|
| 2026-12-22 | 1 | GPT-6.3 Astra | high | 1 | **Not fully blind.** See below. |
| 2026-12-22 | 1 | Claude Opus 5.6 | medium | 1 | One prompt, no other input. |
| 2026-12-23 | 2 | Claude Opus 5.6 | high | 1 | One prompt, no other input. |
| 2026-12-23 | 2 | GPT-6.3 Astra | high | 1 | One prompt. Commands were approved by hand. |

**Level 1, GPT-6.3 Astra.** Codex's own sandbox could not start inside the container, so a first
session ended without reading the task or writing code. In the second session the prompt misspelled
the output file name. The operator interrupted it and sent a one-line correction, about the file name
only. Commands were approved by hand. The recorded submission comes from that second session.

**Level 2, GPT-6.3 Astra.** The same sandbox problem occurred, so the operator approved the commands
that Codex asked to run outside it. No hints were given.

**Excluded session.** On 2026-12-22 a model session was started inside the development repository by
mistake. It could see the README and the file names of the reference solutions. Its submission passed
Level 1 (reward 1), but it is not counted for or against any model and its code is not included. It
exposed a bug in the public test runner, which was fixed before the four runs above.

## Limits of this evidence

- One counted run per model and level gives no useful estimate of a pass rate.
- Level 1 is not a fair comparison: effort levels differed and one run was corrected midway.
- Models are combined with their command-line tools, so the results describe the pair.
- The container had internet access, which the tools need. The transcripts were checked for web
  tools and common download commands and showed none. They are not published.
- Level 2 was designed after both models had passed Level 1.

## Running another evaluation

```
docker build -t publish-eval eval
python make_eval.py ../runs --main 1 --control 0        # Level 1: ../runs/main-01
python -m level2.make_eval ../runs-l2 1                 # Level 2: ../runs-l2/run-01
docker run -it --rm -v "<absolute path of the run folder>:/work" publish-eval
```

Inside the container, log in and start one of:

```
claude --strict-mcp-config --disallowedTools "WebSearch,WebFetch" --dangerously-skip-permissions
codex --dangerously-bypass-approvals-and-sandbox
```

The bypass flags are meant for this throwaway container only. Codex needs its flag because its own
sandbox does not start there. Give the prompt above, then grade outside the container:

```
python -m grader.grade ../runs/main-01/solution.py       # Level 1
python -m level2.grade ../runs-l2/run-01/solution.py     # Level 2
```
