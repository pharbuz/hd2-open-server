"""Agent-workflow configuration stays valid (agents, skills, settings, docs, isolation)."""

from __future__ import annotations

import shutil
from pathlib import Path

from sync_skills import drift
from validate_workflow import MAX_LESSONS, OPERATOR_SKILL, parse_frontmatter, validate

ROOT = Path(__file__).resolve().parents[2]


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
    for rel in (".claude", ".agents", "docs", ".github", "tools", "src", "tests"):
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
    claude = root / "CLAUDE.md"
    claude.write_text(claude.read_text(encoding="utf-8").replace(" reviewer,", ""), "utf-8")
    (root / ".claude" / "skills" / "hd2-resume" / "SKILL.md").write_text("edited mirror")
    (root / "src" / "hd2server" / "leak.py").write_text("import hd2dev\n")
    errors = "\n".join(validate(root))
    assert ".hermes.md" in errors
    assert "read-only role" in errors
    assert "CLAUDE.md: does not name the roles ['reviewer']" in errors
    assert "out of sync" in errors
    assert "must not import hd2dev" in errors


def test_validator_detects_structural_faults(tmp_path: Path) -> None:
    root = _copy_config(tmp_path)
    server = root / "src" / "hd2server"
    (server / "gamefiles" / "wrong.py").write_text("from hd2server.session import maps\n")
    (server / "directplay" / "wrong.py").write_text(
        "from hd2server import (\n    bits,\n    rotation,\n)\n"
    )
    (server / "extra").mkdir()
    (server / "extra" / "__init__.py").write_text("")
    (root / "tests" / "net").mkdir()
    (root / "tests" / "net" / "test_old.py").write_text("")
    (root / "docs" / "protocol.md").write_text(
        "`src/hd2server/net/host.py`, `uv run python tools/gone.py`, `tests/none_*.py`, `tools/check.py`"
    )
    errors = "\n".join(validate(root))
    assert "gamefiles must not import ['session']" in errors
    assert "directplay must not import ['rotation']" in errors
    assert "src/hd2server/extra" in errors
    assert "tests/net/test_old.py" in errors
    for gone in ("src/hd2server/net/host.py", "tools/gone.py", "tests/none_*.py"):
        assert f"docs/protocol.md: {gone} does not exist" in errors
    assert "tools/check.py" not in errors


def test_validator_limits_what_the_operator_adds(tmp_path: Path) -> None:
    root = _copy_config(tmp_path)
    skill = root / OPERATOR_SKILL
    text = skill.read_text(encoding="utf-8")
    skill.write_text(text + "- always do this\n", encoding="utf-8")
    assert any("how seen" in e for e in validate(root))
    lesson = "- 2026-12-23 windows: a fact — screenshot\n"
    skill.write_text(text + lesson * MAX_LESSONS, encoding="utf-8")
    assert any("at most" in e for e in validate(root))


def test_validator_requires_deny_rules(tmp_path: Path) -> None:
    root = _copy_config(tmp_path)
    settings = root / ".claude" / "settings.json"
    settings.write_text(settings.read_text().replace('"Bash(git clean:*)",', ""))
    assert any("git clean" in e for e in validate(root))
