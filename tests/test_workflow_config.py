"""Agent-workflow configuration stays valid (agents, skills, settings, docs, isolation)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from sync_skills import drift  # noqa: E402
from validate_workflow import parse_frontmatter, validate  # noqa: E402


def test_repository_workflow_config_is_valid() -> None:
    assert validate(ROOT) == []


def test_skill_mirror_in_sync() -> None:
    assert drift(ROOT / ".agents" / "skills", ROOT / ".claude" / "skills") == []


def test_frontmatter_parser() -> None:
    assert parse_frontmatter("---\nname: a\ndescription: b: c\n---\nbody") == {
        "name": "a",
        "description": "b: c",
    }
    assert parse_frontmatter("no front matter") is None
    assert parse_frontmatter("---\nname: a\n") is None  # unterminated


def _copy_config(tmp_path: Path) -> Path:
    for rel in (".claude", ".agents", "docs", ".github", "tools", "src"):
        shutil.copytree(ROOT / rel, tmp_path / rel, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in ("AGENTS.md", "CLAUDE.md", "PLAN.md", "STATUS.md", "README.md", ".gitignore"):
        shutil.copy2(ROOT / rel, tmp_path / rel)
    assert validate(tmp_path) == []
    return tmp_path


def test_validator_detects_violations(tmp_path: Path) -> None:
    root = _copy_config(tmp_path)
    (root / ".hermes.md").write_text("shadow")
    reviewer = root / ".claude" / "agents" / "reviewer.md"
    reviewer.write_text(reviewer.read_text().replace("tools: Read,", "tools: Write, Read,"))
    (root / ".claude" / "skills" / "hd2-resume" / "SKILL.md").write_text("edited mirror")
    (root / "src" / "hd2server" / "leak.py").write_text("import hd2dev\n")
    errors = "\n".join(validate(root))
    assert ".hermes.md" in errors
    assert "read-only role" in errors
    assert "out of sync" in errors
    assert "must not import hd2dev" in errors


def test_validator_requires_deny_rules(tmp_path: Path) -> None:
    root = _copy_config(tmp_path)
    settings = root / ".claude" / "settings.json"
    settings.write_text(settings.read_text().replace('"Bash(git push:*)",', ""))
    assert any("git push" in e for e in validate(root))
