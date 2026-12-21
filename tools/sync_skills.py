"""Mirror canonical skills from .agents/skills (Hermes) to .claude/skills (Claude Code).

Usage: uv run python tools/sync_skills.py [--check]
``--check`` reports drift without writing (exit 1 on drift).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".agents" / "skills"
MIRROR = ROOT / ".claude" / "skills"


def _files(base: Path) -> dict[str, bytes]:
    if not base.is_dir():
        return {}
    return {
        p.relative_to(base).as_posix(): p.read_bytes()
        for p in sorted(base.rglob("*"))
        if p.is_file() and p.name != ".DS_Store"
    }


def drift(source: Path = SOURCE, mirror: Path = MIRROR) -> list[str]:
    """Relative paths that differ between source and mirror."""
    src, dst = _files(source), _files(mirror)
    return sorted(k for k in src.keys() | dst.keys() if src.get(k) != dst.get(k))


def sync(source: Path = SOURCE, mirror: Path = MIRROR) -> list[str]:
    changed = drift(source, mirror)
    if changed:
        if mirror.exists():
            shutil.rmtree(mirror)
        shutil.copytree(source, mirror, ignore=shutil.ignore_patterns(".DS_Store"))
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    ns = parser.parse_args()
    if ns.check:
        changed = drift()
        for path in changed:
            print(f"drift: {path}")
        return 1 if changed else 0
    for path in sync():
        print(f"synced: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
