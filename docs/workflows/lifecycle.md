# Development lifecycle (agent operating model)

Applies to every contributor: Claude Code, Hermes Agent, or a human. Rules and boundaries are
in `AGENTS.md`; this file is the *process*. Rationale: `docs/decisions/0001-*.md`.

## 1. Roles

The **coordinator** is the main session (never a subagent). It owns the plan, delegates,
integrates, commits, and keeps `STATUS.md` true. Role definitions live in `.claude/agents/`
and are used verbatim by both runtimes (Hermes: pass the file as `delegate_task` context).

| Role (file) | Merges | Writes | Never |
|---|---|---|---|
| coordinator (main session) | project coordinator | `PLAN.md`, `STATUS.md`, commits | delegate its own integration/acceptance decision |
| `architect` | software architect, protocol/RE analyst | `docs/` specs, ADRs, analysis notes | edit `src/`; touch game files |
| `implementer` | implementation engineer | `src/`, `tests/` | weaken tests to pass; edit docs it did not change behaviour for |
| `qa-engineer` | QA/test, regression | `tests/`, `docs/testing/` | change production code |
| `reviewer` | independent code reviewer | nothing (read-only report) | review its own work; fix code |
| `platform-engineer` | build/env, cross-platform, CI | `src/hd2dev/`, `tools/`, `.github/`, `pyproject.toml` | add dependencies without an ADR |
| `knowledge-manager` | documentation & knowledge | `docs/`, `README.md`, `STATUS.md` drafts | invent findings; drop confidence labels |

Separate reviewer = independence. Architect+RE, build+cross-platform, docs+knowledge are merged
because splitting them adds hand-offs without adding independence. A GUI "computer operator"
is not an agent here: live game work follows `docs/workflows/live-game-validation.md`;
in-game interaction is done by a human or a desktop-capable agent the user enables.

## 2. Stages

Each stage lists input → output → acceptance. A task may skip stages that do not apply
(e.g. a doc fix skips 3–5) but never skips 6–8.

| # | Stage | Owner | Input | Output | Acceptance |
|---|---|---|---|---|---|
| 0 | Resume | coordinator | repo | oriented session | Section 4 checklist done |
| 1 | Requirements | coordinator | `PLAN.md` backlog item, user request | task entry in `STATUS.md` (ID, goal, acceptance) | acceptance criteria are testable |
| 2 | Specification | architect | task, evidence (captures, docs, specs) | spec section in `docs/` with confidence labels | no `[HYPOTHESIS]` drives code; byte layouts cite evidence |
| 3 | Decomposition | coordinator | spec | ≤5 sub-tasks, each one commit | each sub-task has its own check |
| 4 | Implementation | implementer | sub-task + spec | code + tests | new tests fail before / pass after; gates green |
| 5 | Testing | qa-engineer | diff | added regression/edge tests, test report | `uv run python tools/check.py` green; deterministic |
| 6 | Review | reviewer | diff + spec | findings list (severity, file:line) | no unresolved `blocker`/`major` |
| 7 | Documentation | knowledge-manager | merged change | updated docs, labels | docs match code; no duplicated facts |
| 8 | Commit & track | coordinator | green tree | local commit, `STATUS.md` updated | `git status` clean except known-ignored |

Tasks that need runtime observations or interop validation follow
`docs/workflows/live-game-validation.md` in stage 5 (the game must be running); without it
the result is reported as *unit-verified only* or as *blocked*.

## 3. Budgets and stopping conditions

| Budget | Limit | When exceeded |
|---|---|---|
| Fix attempts for one failing check | 3 | stop, write blocker report |
| Subagent invocations per task | 6 | stop, re-plan with smaller tasks |
| Subagent nesting depth | 1 (coordinator → role) | never exceed |
| Same hypothesis retried without new evidence | 1 | require new evidence |
| Unattended wall-clock per task | 60 min | checkpoint commit (if green) + status update |
| Long-running processes | started in background, stopped by PID by whoever started them | never leave orphans |

Stop immediately and escalate (see `AGENTS.md` §Safety) on: any need for credentials,
pushing/publishing, admin/system changes, touching the game directory, network activity
beyond localhost/LAN test peers, or deleting data not created in this task.

## 4. Resume protocol (after reset, restart, or interruption)

1. `git status`, `git log --oneline -10` — what is committed; inspect uncommitted diffs.
2. Read `STATUS.md` (In progress / Blockers / Next actions) and the relevant `PLAN.md` item.
3. `uv run python tools/check.py` — establish the baseline before changing anything.
4. If the tree has uncommitted work: run the gates; green and coherent → commit it as the
   in-progress task; red → keep it, record it under *In progress*, and fix or revert only the
   parts you can attribute (never discard work you did not create without asking).
5. Continue with the first *Next action* that is not blocked.

The conversation is never the source of truth; if a fact is only in chat, write it down.

## 5. Recovery from failed attempts

- Never leave the tree red at the end of a session: commit only green states; park red work
  on a local branch `wip/<task-id>` and record it in `STATUS.md`.
- Revert with `git revert` / `git restore <file>` for your own changes only.
- Record what failed and why in `STATUS.md` (one line) so it is not retried blindly.

## 6. Blocker report (template — paste into `STATUS.md` → Blockers)

```text
BLOCKER <task-id> — <one-line summary>
Needed: <exact access/decision/resource>
Tried: <attempts with outcome, max 3 lines>
Evidence: <file paths, command + exit code>
Impact: <what is blocked; what continues meanwhile>
Unblock action for the human: <exact command or decision>
```

## 7. Definition of done (any task)

- Acceptance criteria met and demonstrated by a command whose output was actually observed.
- `uv run python tools/check.py` exits 0.
- Docs updated with confidence labels; `STATUS.md` updated; one local commit.
- Claims say what was verified and how (unit, capture replay, real client, platform).
