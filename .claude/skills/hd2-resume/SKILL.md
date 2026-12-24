---
name: hd2-resume
description: Start or resume work on the HD2 server repository after a context reset, restart or interruption. Rebuilds state from git, STATUS.md and PLAN.md, runs the gates, and picks the next action.
---

# Resume the HD2 server workflow

The repository is the memory. Do not rely on earlier conversation content.

1. Orient:
   - `git status --short` and `git log --oneline -10`
   - Read `STATUS.md` (sections *In progress*, *Blockers*, *Next actions*).
   - Read the `PLAN.md` milestone the next action belongs to.
2. Baseline: `uv run python tools/check.py`. Record the result line.
   - If it fails before you changed anything, the first task is to restore green
     (or record a blocker if the failure is environmental, e.g. missing Python 3.15).
3. Uncommitted work: follow `docs/workflows/lifecycle.md` §4 step 4. Never discard changes
   you did not create without asking the human.
4. Environment (only if the task needs the game or a runner):
   `uv run python -m hd2dev doctor`.
5. Choose the first unblocked *Next action*; write its task entry (ID, goal, acceptance) into
   `STATUS.md` → *In progress* before starting.
6. Continue with the `hd2-deliver-task` procedure, task after task, until its step 10 says stop.

Output a 5-line orientation summary: HEAD, gate result, uncommitted state, chosen task,
known blockers.
