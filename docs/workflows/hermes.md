# Hermes Agent integration

Inspected on macOS on 2026-12-21. Everything below was verified against the installed
version; nothing is assumed from other Hermes releases.

## Installed version

`hermes --version` → `Hermes Agent v1.0.7 (2026.9.24) · stable`, install method `git`,
install dir `~/.hermes/hermes-agent`, Python 3.14 (its own venv). Desktop app at
`/Applications/Hermes.app`. Configuration home `~/.hermes/` (`config.yaml`, `.env`,
`skills/`, `plugins/`, `memories/`).

## Supported mechanisms used by this project

| Mechanism | Evidence (installed source) | How this repo uses it |
|---|---|---|
| Project context file | `agent/prompt_builder.py`: priority `.hermes.md`/`HERMES.md` > `AGENTS.md` (git-root→cwd chain) > `CLAUDE.md` > `.cursorrules`; first non-empty type wins | `AGENTS.md` is loaded automatically when Hermes runs with cwd inside the repo. `CLAUDE.md` is shadowed (by design). No `.hermes.md` (validator enforces). |
| Project skills | `agent/skill_utils.py`: `<git root>/.hermes/skills` and `<git root>/.agents/skills`, loaded only if the root is in `skills.trusted_project_dirs`; each SKILL.md is scanned by `skills_guard` | Canonical skills in `.agents/skills/`. Requires one-time `hermes skills trust <repo>`. |
| Subagents | `tools/delegate_task_tool.py`: `delegate_task(tasks=[{goal, context, output_schema?, images?, group?}])`; no agent-definition files; depth from `delegation.max_spawn_depth` (observed `1`) | Coordinator passes `.claude/agents/<role>.md` text as `context` (see `hd2-coordinate` skill). |
| Model routing | `delegation.backend` (`default` observed), `delegation.model`/`provider` | Not changed. Observed: children use `gpt-6.2-sol` via `openai-codex`. Per-role routing is the user's decision (cost/accounts); see below. |

Not used: Hermes profiles, kanban, cron, `hermes project` workspaces — not needed for this
workflow (YAGNI); they can be added later without changing the repo layout.

## One-time setup (per machine)

```bash
cp ~/.hermes/config.yaml ~/.hermes/config.yaml.bak-$(date -u +%Y%m%dT%H%M%SZ)
hermes skills trust /path/to/hd2_multi
hermes skills list | grep hd2-
```

`trust` adds the repo root to `skills.trusted_project_dirs` in `~/.hermes/config.yaml`.
Undo: `hermes skills untrust /path/to/hd2_multi`. Never edit Hermes config files by hand
(Hermes refuses agent writes to them; use `hermes config set`).

## Starting / resuming with Hermes

```bash
cd /path/to/hd2_multi
hermes chat        # then: "Load the hd2-resume skill and continue."
```

Hermes reads `AGENTS.md` and offers the `hd2-*` skills. Continue a previous session with
`hermes --continue`, but treat the repo (not the session) as the source of truth.

## Optional: per-role model routing

The historical setup used a `model_map` delegation backend from the `advanced-delegation`
plugin, which is **not installed on this Mac** (`~/.hermes/plugins` contains no such plugin;
`delegation.backends: {}`). Configuring it needs provider accounts and is a cost decision, so
it is left to the user. Lessons from history: routing changes apply to **new** sessions only,
and each child's reported model must be checked.

## Status on this Mac (2026-12-21) — verified

- Backup: `~/.hermes/config.yaml.bak-20261221T165657Z`; the only config change is
  `skills.trusted_project_dirs: [<repo>]` (diffed).
- `hermes skills list` (cwd = repo) shows `hd2-coordinate`, `hd2-deliver-task`, `hd2-resume`
  with source `project`.
- `hermes prompt-size` (cwd = repo) includes the section `context (AGENTS.md/cwd files)`.
- Not verified: a live Hermes chat turn using the skills (would consume model quota).
