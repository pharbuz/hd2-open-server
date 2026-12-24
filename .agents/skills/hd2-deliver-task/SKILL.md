---
name: hd2-deliver-task
description: Deliver one HD2 server task end to end - spec, TDD implementation, tests, independent review, docs, gates, commit and pull request - within the project's retry budgets. Use for any code or protocol change.
---

# Deliver one task

Process and budgets: `docs/workflows/lifecycle.md`. Rules: `AGENTS.md`.

0. **Branch**: `feature/<id>` or `bugfix/<id>` from an up-to-date `develop` (lifecycle §9).
1. **Task entry** in `STATUS.md` → *In progress*: `ID — goal — acceptance criteria`.
2. **Spec** (architect role) when bytes, state machines or module boundaries change.
   Evidence and confidence labels required; hypotheses get an experiment, not code.
3. **Implement** (implementer role): failing test first, then code, until
   `uv run python tools/check.py` exits 0. Max 3 attempts per failing check.
4. **Test** (qa-engineer role): edge cases, malformed input, determinism. If the task needs
   runtime observations, delegate them to the game-operator role
   (`docs/workflows/live-game-validation.md`).
5. **Review** (reviewer role, independent): resolve every blocker/major; max 2 rounds.
   When a trigger of lifecycle §2 (stage 6b) applies, also the structure-reviewer role; its findings
   become tasks of their own.
6. **Docs** (knowledge-manager role): update the single home of each fact; state the
   verification level (unit / capture replay / real client / platform).
7. **Gates**: `uv run python tools/check.py` — paste the final result line.
8. **Commit** (coordinator only), message `<area>: <what>` + why in the body. Update `STATUS.md` (task → Done, next
   actions); with several agents at once put that text into the commit message instead (lifecycle §8).
9. **Pull request** into `develop` and its merge: skill `hd2-pull-request`.
10. **Go on or stop**: the `continuation-judge` role decides (lifecycle §2, stage 10); on `CONTINUE` start its task at step 0.

Stop and write a blocker report (lifecycle §6) when a budget is exhausted or an action needs
human authorization (`AGENTS.md` → Safety).

Small changes (docs typo, one-line fix with an existing test) may skip steps 2, 4 and 5 but
never 7 to 10.
