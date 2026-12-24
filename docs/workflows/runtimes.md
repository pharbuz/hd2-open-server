# Which agents can run this process

The process is written for any coding agent; each runtime needs only what it does not read by itself. Sources: the vendors'
documentation, read on 2026-12-23. "Used" means that the runtime has really worked in this repository.

| Runtime | Rules `AGENTS.md` | Procedures `.agents/skills/` | Roles `.claude/agents/` | Denied actions enforced | Status |
|---|---|---|---|---|---|
| Claude Code | through `CLAUDE.md` | mirror in `.claude/skills/` | native subagents | yes, `.claude/settings.json` | used |
| Hermes Agent | native | native, after `hermes skills trust` | text passed as `context` (`docs/workflows/hermes.md`) | no | set up; skills listed, no task run since |
| OpenAI Codex | native (first 32 KiB) | native | not read (own format: TOML in `.codex/agents/`): read the role file | no | documentation only |
| Gemini CLI | needs `context.fileName: ["AGENTS.md"]` in its settings | native | not read (`.gemini/agents/*.md`): read the role file | no | documentation only |
| GitHub Copilot | not checked | native (also reads `.claude/skills/`) | not checked: read the role file | no | documentation only |
| Cursor | not checked | not checked | not checked: read the role file | no | not checked |

Add an adapter for a runtime when somebody uses it, not before. An adapter points to the shared files; it never copies them.

## Without native subagents

The main session plays the roles one after the other: read `.claude/agents/<role>.md`, do that part, write its deliverable
down. The `reviewer`, the `structure-reviewer` and the `continuation-judge` must still be independent: start a new session that gets only the diff or
the tree, the specification and the role file; the judge also gets the human's words and the open questions.

## Where only prose protects

`.claude/settings.json` stops destructive git and writes to the game folder in Claude Code only. The rules for the game folder cover the file tools and
`game/` inside the project: not shell commands, and not a copy reached through `HD2_GAME_DIR`. In every other
runtime the *Safety boundaries* of `AGENTS.md` are instructions, so set the equivalent denials in that runtime before
letting it work unattended.
