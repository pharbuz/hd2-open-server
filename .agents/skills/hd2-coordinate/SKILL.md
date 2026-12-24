---
name: hd2-coordinate
description: Coordinate the HD2 server agent team - choose roles, delegate bounded tasks to subagents in Claude Code, Hermes or another runtime, verify their results on evidence, and integrate. Use when a task benefits from separate specialist roles or independent review.
---

# Coordinate the agent team

You are the coordinator (main session). Roles are defined once in `.claude/agents/*.md`
(architect, implementer, qa-engineer, reviewer, platform-engineer, knowledge-manager,
structure-reviewer, game-operator, continuation-judge).

## Delegating

- **Claude Code:** invoke the subagent by name (Agent tool, `subagent_type` = role name).
- **Hermes Agent:** there is no agent-file format. Call `delegate_task` with
  `goal` = the bounded task and `context` = the full text of `.claude/agents/<role>.md`
  followed by the task's files, acceptance criteria and constraints. Each child sees only its
  own context, so repeat shared constraints. Check the model each child reports; do not assume
  routing applied.
- **Any other runtime:** `docs/workflows/runtimes.md`.
- One role per subagent, one task per delegation, depth 1 (subagents never delegate).
- Give every task: goal, files in scope, acceptance criteria, what not to touch, expected
  final-message format (from the role file).

## Verifying results

A subagent's report is a claim, not evidence. Before accepting:
- read the diff (`git diff`), rerun `uv run python tools/check.py` yourself;
- for protocol claims, check the cited capture frames or tests;
- for "works with the client" claims, require the runbook record
  (`docs/runbooks/client-interop-test.md`) and look at the screenshots it names;
- after a `game-operator` run, read the diff of `hd2-operate-game`: each lesson must come from that
  session's observations and must not widen what the operator may do.

## Parallelism

Parallelize only tasks with disjoint file sets (e.g. architect on docs while
platform-engineer works on `src/hd2dev`). Never two writers on the same files,
never two game operators. Several sessions or runtimes at once: `docs/workflows/lifecycle.md` §8.

## Budgets

Max 6 delegations per task (the `continuation-judge` not counted), max 2 review rounds, max 3 fix attempts per failing check.
On exhaustion: blocker report in `STATUS.md`, then move to the next unblocked task.

## Go on or stop

After every merged or blocked task ask the `continuation-judge` (lifecycle §2, stage 10), a new one each time. Give it the human's latest
instructions word for word, unanswered questions, the results of the last two tasks, what is running and limits that were reported; not your wish.
Check that the task it names exists and needs no approval that is missing, then start it. Tell the human in one line what is done and what comes next.

## End of session

Knowledge-manager pass → gates → commit → `STATUS.md` *Next actions* executable by a cold
start.
