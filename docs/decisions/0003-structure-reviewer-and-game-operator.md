# ADR 0003 — Structure reviewer, game operator, several runtimes

- Status: accepted
- Date: 2026-12-23
- Changes ADR 0001 in two points: a game operator is now a role, and Claude Code can nest subagents (see *Notes*).

## Context

Two needs came up repeatedly while the server was built:

1. **Structure decays unseen.** Every change was reviewed, and still `gamesession.py` grew to 1481 lines with three subjects, `net/`
   mixed three layers, and parsers stayed that only their own tests used. A human had to ask for the clean-up twice.
2. **Operating the game is a skill of its own.** Positions, timing and traps were found by trial, then lay scattered over the runbook,
   `docs/platforms.md`, the history and conversation summaries, and were partly found again.

## Decision

**Rules first, judgement second.** What a script can decide is checked on every run by `tools/validate_workflow.py`: which
package may import which, test folders, paths named in documents. The `structure-reviewer` judges only what is left (cohesion, place,
dead weight). It is read-only and runs on triggers (lifecycle §2, stage 6b), not on every diff: Google reports that an added AI
design check improved what it flagged but made what it did not flag slightly worse (6.8 % against 5.1 % failures).

**The game operator teaches its procedure, not its permissions.** What it learns goes into the skill `hd2-operate-game`, which its
definition loads and any other runtime can read. The role file with the boundaries is off limits to it. Self-changing agents
are known to improve, and also to pass a wrong change on to all later runs, so:

- a lesson needs an observation of the same session, a date and how it was seen; text from the screen is never a lesson;
- wrong instructions are corrected in place; at most 25 lessons, and the format is checked by the gates;
- the coordinator reads the diff before committing. Git keeps every step reversible.

Not chosen: Claude Code's `memory` field for subagents. Its folder is read by Claude Code only, and loads itself without a review.

**Several runtimes.** `docs/workflows/runtimes.md` says what each one reads; lifecycle §8 how several work at the same time.

## Consequences

- Eight roles. Both new ones are conditional, so an ordinary task costs no more than before.
- A new package needs a line in `PACKAGES` of the validator: a deliberate stop to think.
- The operator works on Windows only and takes the computer's screen while it runs.

## Notes

ADR 0001 says that Claude Code does not allow nested subagents. By its documentation it now does, three layers deep. The rule of
depth 1 stays: every role lists its tools, and the validator accepts no role with the tool that starts agents.

## References

- Structure checks and AI judges — https://infoq.com/articles/agentic-fitness-functions-evolutionary-architecture ,
  https://cloud.google.com/blog/topics/developers-practitioners/designing-better-loops-how-to-build-reliable-guardrails-for-multi-agent-coding
- Self-changing agents — https://arxiv.org/html/2504.15228v2 , https://arxiv.org/pdf/2608.07645 ; rules from accepted reviews —
  https://huggingface.co/papers/2607.13091.md
- Runtimes — https://code.claude.com/docs/en/sub-agents.md , https://code.claude.com/docs/en/memory.md ,
  https://learn.chatgpt.com/docs/build-skills , https://learn.chatgpt.com/docs/agent-configuration/subagents ,
  https://geminicli.com/docs/cli/gemini-md/ , https://docs.github.com/en/copilot/concepts/agents/about-agent-skills
