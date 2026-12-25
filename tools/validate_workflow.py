"""Validate the agent-workflow configuration and the structure of the repository.

Usage: uv run python tools/validate_workflow.py
Exit 0 when valid; otherwise prints one ``error:`` line per problem and exits 1.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sync_skills import drift  # noqa: E402  (tools/ is not a package)

REQUIRED_ROLES = {
    "architect",
    "implementer",
    "qa-engineer",
    "reviewer",
    "platform-engineer",
    "knowledge-manager",
    "structure-reviewer",
    "game-operator",
    "continuation-judge",
}
READ_ONLY_ROLES = {"reviewer", "structure-reviewer", "continuation-judge"}
ROLE_LISTS = (
    "CLAUDE.md",
    "docs/workflows/lifecycle.md",
    ".agents/skills/hd2-coordinate/SKILL.md",
)
WRITE_TOOLS = {"Write", "Edit", "NotebookEdit"}
KNOWN_TOOLS = {
    "Read",
    "Grep",
    "Glob",
    "Bash",
    "Write",
    "Edit",
    "NotebookEdit",
    "WebFetch",
    "WebSearch",
}
REQUIRED_DENY = {
    "Bash(git reset --hard:*)",
    "Bash(git clean:*)",
    "Edit(/game/**)",
    "Write(/game/**)",
    "Read(./.env)",
}
REQUIRED_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    "PLAN.md",
    "STATUS.md",
    "README.md",
    "docs/protocol.md",
    "docs/reverse-engineering.md",
    "docs/platforms.md",
    "docs/workflows/lifecycle.md",
    "docs/workflows/hermes.md",
    "docs/workflows/runtimes.md",
    "docs/workflows/live-game-validation.md",
    "docs/knowledge/history.md",
    "docs/testing/strategy.md",
    "docs/runbooks/client-interop-test.md",
    "docs/decisions/0001-agent-workflow-architecture.md",
    "docs/decisions/0002-cross-platform-game-runner.md",
    ".github/workflows/ci.yml",
    "tools/check.py",
    "tools/merge_pr.py",
)
REQUIRED_GITIGNORE = ("/game/", ".hd2dev.toml", "/logs/", "settings.local.json")
# Files that would shadow AGENTS.md for Hermes (.hermes.md > AGENTS.md > CLAUDE.md).
SHADOWING_FILES = (".hermes.md", "HERMES.md")
SKILL_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_DESCRIPTION = 1024
# What each package of the server may import from the others.
PACKAGES = {
    "directplay": {"bits", "udp"},
    "gamefiles": set[str](),
    "gamespy": set[str](),
    "session": {"bits", "gamefiles", "udp"},
}
TEST_FOLDERS = {*PACKAGES, "dev"}
# Dated records keep the paths of their time.
HISTORICAL = ("docs/reviews/", "docs/decisions/", "docs/knowledge/")
REPO_PATH = re.compile(
    r"(?<![\w./~<>-])(?:src|tests|tools|docs|\.agents|\.claude|\.github)/[\w./*{-]*[\w*/]"
)
# Named in documents, but not part of the repository: a personal file, a file of Hermes.
NOT_TRACKED = {".claude/settings.local.json", "tools/delegate_task_tool.py"}
OPERATOR_SKILL = ".agents/skills/hd2-operate-game/SKILL.md"
LESSON = re.compile(r"- \d{4}-\d\d-\d\d (windows|macos|linux): .+ — .+")
MAX_LESSONS = 25


def parse_frontmatter(text: str) -> dict[str, str] | None:
    """Parse flat ``key: value`` YAML front matter; ``None`` if absent or malformed."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    result: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return result
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep or not key.strip() or key != key.strip():
            return None
        result[key.strip()] = value.strip()
    return None


def _check_agents(root: Path) -> list[str]:
    errors: list[str] = []
    agents_dir = root / ".claude" / "agents"
    found: set[str] = set()
    for path in sorted(agents_dir.glob("*.md")):
        meta = parse_frontmatter(path.read_text(encoding="utf-8"))
        rel = path.relative_to(root).as_posix()
        if meta is None:
            errors.append(f"{rel}: missing or malformed front matter")
            continue
        name = meta.get("name", "")
        found.add(name)
        if name != path.stem:
            errors.append(f"{rel}: name {name!r} must equal file name {path.stem!r}")
        if not meta.get("description"):
            errors.append(f"{rel}: description is required")
        tools = {t.strip() for t in meta.get("tools", "").split(",") if t.strip()}
        if not tools:
            errors.append(f"{rel}: explicit tools list required (least privilege)")
        if unknown := tools - KNOWN_TOOLS:
            errors.append(f"{rel}: unknown tools {sorted(unknown)}")
        for skill in filter(None, (s.strip() for s in meta.get("skills", "").split(","))):
            if not (root / ".agents" / "skills" / skill / "SKILL.md").is_file():
                errors.append(f"{rel}: unknown skill {skill!r}")
        if name in READ_ONLY_ROLES and tools & WRITE_TOOLS:
            errors.append(f"{rel}: read-only role must not have {sorted(tools & WRITE_TOOLS)}")
    if missing := REQUIRED_ROLES - found:
        errors.append(f".claude/agents: missing roles {sorted(missing)}")
    for rel in ROLE_LISTS:
        path = root / rel
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        # Whole names: "structure-reviewer" does not name the reviewer.
        named = set(re.findall(r"[a-z]+(?:-[a-z]+)*", text))
        if unnamed := sorted(found - named):
            errors.append(f"{rel}: does not name the roles {unnamed}")
    return errors


def _check_skills(root: Path) -> list[str]:
    errors: list[str] = []
    source = root / ".agents" / "skills"
    skill_files = sorted(source.glob("*/SKILL.md"))
    if not skill_files:
        errors.append(".agents/skills: no skills found")
    for path in skill_files:
        rel = path.relative_to(root).as_posix()
        meta = parse_frontmatter(path.read_text(encoding="utf-8"))
        if meta is None:
            errors.append(f"{rel}: missing or malformed front matter")
            continue
        name = meta.get("name", "")
        if name != path.parent.name or not SKILL_NAME.match(name) or len(name) > 64:
            errors.append(f"{rel}: name {name!r} must be kebab-case and equal the directory")
        description = meta.get("description", "")
        if not description or len(description) > MAX_DESCRIPTION:
            errors.append(f"{rel}: description must be 1..{MAX_DESCRIPTION} characters")
    for rel in drift(source, root / ".claude" / "skills"):
        errors.append(f".claude/skills/{rel}: out of sync (run tools/sync_skills.py)")
    return errors


def _check_settings(root: Path) -> list[str]:
    path = root / ".claude" / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f".claude/settings.json: {exc}"]
    permissions = data.get("permissions", {}) if isinstance(data, dict) else {}
    deny = set(permissions.get("deny", [])) if isinstance(permissions, dict) else set()
    allow = set(permissions.get("allow", [])) if isinstance(permissions, dict) else set()
    errors = [f".claude/settings.json: deny rule missing: {rule}" for rule in REQUIRED_DENY - deny]
    if overlap := allow & deny:
        errors.append(f".claude/settings.json: rules both allowed and denied: {sorted(overlap)}")
    if any(rule in allow for rule in ("Bash", "Bash(*)", "Bash(*:*)")):
        errors.append(".claude/settings.json: unrestricted Bash must not be allowed")
    return errors


def _check_context(root: Path) -> list[str]:
    errors: list[str] = []
    for rel in REQUIRED_FILES:
        if not (root / rel).is_file():
            errors.append(f"{rel}: required file missing")
    claude = root / "CLAUDE.md"
    if claude.is_file() and "@AGENTS.md" not in claude.read_text(encoding="utf-8").split():
        errors.append("CLAUDE.md: must import @AGENTS.md (single source of truth)")
    for name in SHADOWING_FILES:
        if (root / name).exists():
            errors.append(f"{name}: would shadow AGENTS.md in Hermes; remove it")
    gitignore = root / ".gitignore"
    text = gitignore.read_text(encoding="utf-8") if gitignore.is_file() else ""
    for entry in REQUIRED_GITIGNORE:
        if entry not in text:
            errors.append(f".gitignore: missing {entry!r}")
    ci = root / ".github" / "workflows" / "ci.yml"
    if ci.is_file() and "tools/check.py" not in ci.read_text(encoding="utf-8"):
        errors.append(".github/workflows/ci.yml: must run tools/check.py")
    return errors


def _check_isolation(root: Path) -> list[str]:
    errors: list[str] = []
    pattern = re.compile(r"^\s*(from|import)\s+hd2dev\b", re.MULTILINE)
    for path in sorted((root / "src" / "hd2server").rglob("*.py")):
        if pattern.search(path.read_text(encoding="utf-8")):
            errors.append(f"{path.relative_to(root).as_posix()}: hd2server must not import hd2dev")
    return errors


def _check_lessons(root: Path) -> list[str]:
    """The game operator adds to its own procedure; keep the additions short and dated."""
    path = root / OPERATOR_SKILL
    if not path.is_file():
        return [f"{OPERATOR_SKILL}: required file missing"]
    _, heading, text = path.read_text(encoding="utf-8").partition("\n## Lessons\n")
    if not heading:
        return [f"{OPERATOR_SKILL}: section 'Lessons' missing"]
    lessons = [line for line in text.splitlines() if line.strip()]
    errors = [
        f"{OPERATOR_SKILL}: not 'date platform: fact — how seen': {line[:60]!r}"
        for line in lessons
        if not LESSON.fullmatch(line)
    ]
    if len(lessons) > MAX_LESSONS:
        errors.append(f"{OPERATOR_SKILL}: {len(lessons)} lessons, at most {MAX_LESSONS}")
    return errors


def _server_imports(source: str) -> set[str]:
    """Packages and modules directly under ``hd2server`` that a file imports."""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # The project uses absolute imports; do not let one pass unseen.
                names.append("hd2server.<relative import>")
            else:
                names += [f"{node.module}.{alias.name}" for alias in node.names]
    return {name.split(".")[1] for name in names if name.startswith("hd2server.")}


def _check_structure(root: Path) -> list[str]:
    errors: list[str] = []
    server = root / "src" / "hd2server"
    for folder in sorted(p for p in server.iterdir() if (p / "__init__.py").is_file()):
        if folder.name not in PACKAGES:
            errors.append(f"src/hd2server/{folder.name}: add its dependencies to PACKAGES")
            continue
        for path in sorted(folder.rglob("*.py")):
            used = _server_imports(path.read_text(encoding="utf-8"))
            if wrong := used - PACKAGES[folder.name] - {folder.name}:
                rel = path.relative_to(root).as_posix()
                errors.append(f"{rel}: {folder.name} must not import {sorted(wrong)}")
    for path in sorted((root / "tests").glob("*/test_*.py")):
        if path.parent.name not in TEST_FOLDERS:
            errors.append(f"{path.relative_to(root).as_posix()}: no package of that name")
    documents = [root / name for name in ("AGENTS.md", "CLAUDE.md", "README.md")]
    documents += [
        p for d in ("docs", ".agents", ".claude/agents") for p in (root / d).rglob("*.md")
    ]
    for path in sorted(documents):
        rel = path.relative_to(root).as_posix()
        if rel.startswith(HISTORICAL) or not path.is_file():
            continue
        for target in sorted(set(REPO_PATH.findall(path.read_text(encoding="utf-8")))):
            if "{" in target or target in NOT_TRACKED:
                continue
            if not any(root.glob(target.rstrip("/"))):
                errors.append(f"{rel}: {target} does not exist")
    return errors


def validate(root: Path = ROOT) -> list[str]:
    return [
        *_check_context(root),
        *_check_agents(root),
        *_check_skills(root),
        *_check_settings(root),
        *_check_isolation(root),
        *_check_lessons(root),
        *_check_structure(root),
    ]


def main() -> int:
    errors = validate()
    for error in errors:
        print(f"error: {error}")
    print(f"workflow config: {'OK' if not errors else f'{len(errors)} error(s)'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
