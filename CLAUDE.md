@AGENTS.md

## Claude Code specifics

Everything above is imported from `AGENTS.md`; do not restate rules here.

- Start or resume: run the `hd2-resume` skill (`.claude/skills/hd2-resume/`).
- Subagents: `.claude/agents/` — architect, implementer, qa-engineer, reviewer,
  platform-engineer, knowledge-manager, structure-reviewer, game-operator, continuation-judge. The main session coordinates (`hd2-coordinate` skill).
- Permissions: `.claude/settings.json` allows the gates and read-only git; denies
  destructive git, writes to the game directory and secret files. Personal overrides go in
  `.claude/settings.local.json` (git-ignored); never broaden the shared file to silence prompts.
- Skills are edited in `.agents/skills/` and mirrored with
  `uv run python tools/sync_skills.py`; never edit `.claude/skills/` directly.
