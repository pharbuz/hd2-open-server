# ADR 0005: a judge decides whether the work goes on

Date: 2026-12-24. Status: accepted (user decision).

## Context

The coordinator ended its work after a few tasks and asked the human one question, although other tasks of `PLAN.md` did not depend on the answer.
The user wants an agent that decides about going on, and that normally does so while the application is unfinished and the next steps are possible.

## What others do (read on 2026-12-24)

- Agents in long projects look around, see progress and declare the job done. A list of features with their state, one feature at a time and a
  clean state after each are the answer [Anthropic, harnesses].
- Agents praise their own work; a separate, sceptical evaluator is easier to tune than a self-critical worker [Anthropic, harness design].
- Claude Code has this built in: with `/goal` a second model answers after every turn "not yet met", "met" or "impossible". It wants a measurable
  end, a stated check and, for a bound, a limit of turns or time [Claude Code].
- Loops have limits: Microsoft's orchestration counts rounds without progress and plans again or ends [Microsoft].
- A broad goal is no permission to widen the scope; missing evidence stops a step instead of widening autonomy [Loop Engineering, a preprint
  about one product].
- An experiment of OpenAI ran for about 25 hours on a plan with milestones, checked at each one [OpenAI].

## Decision

- A read-only role, `continuation-judge`, at the new stage 10 of the lifecycle. It answers `CONTINUE <task>` or `STOP <reason>`; the rules are in its file.
- `CONTINUE` is the normal answer. `STOP` has five reasons: finished, the human said so, stalled (two tasks without a result for the same reason), a reported limit, only
  tasks left that need the human.
- An open question blocks only what depends on it. The coordinator asks it and works on; the questions are asked together when the work ends.
- The verdict grants nothing. Safety boundaries, budgets, the review and `tools/merge_pr.py` stay as they are.
- One verdict per finished or blocked task, not per turn: a task here takes up to an hour, and one more agent start is small beside it.

Not chosen: a Stop hook in `.claude/settings.json`. It would run after every turn of every session, also after a plain question, and works in Claude Code
only. The human can add `/goal` for one session, for example:
`/goal the continuation-judge has answered STOP for the state of the repository after the last merge, or stop after 40 turns`.

A trial on the day it was written: given the state after pull request 8 and the open question about the original server, a fresh agent chose the rest of
B17 and listed three questions that wait for the human. The coordinator had stopped there. What it found unclear in the role file is corrected.

## Limits

- Nothing forces the coordinator to ask the judge: it is a rule, not a gate.
- The judge is a language model too. It sees only what is written down; what is missing in `PLAN.md` does not exist for it.
- More work without the human means more merged work that no human has read. By ADR 0004 that may go as far as `main`.
- There is no upper number of tasks: the work ends with a `STOP`, a limit of the runtime, or the human.

## Sources

- https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
- https://www.anthropic.com/engineering/harness-design-long-running-apps
- https://code.claude.com/docs/en/goal
- https://learn.microsoft.com/en-us/agent-framework/workflows/orchestrations/magentic
- https://arxiv.org/abs/2611.18571
- https://developers.openai.com/blog/run-long-horizon-tasks-with-codex
