"""Run every quality gate in order and print one summary line.

Usage: uv run python tools/check.py [--fix]
  --fix   apply Black formatting and Ruff autofixes before checking

Gates: Black, Ruff, mypy (strict), pytest, workflow-config validation, uv lockfile check.
Exit code 0 only if every gate passes. Same command locally and in CI.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def _gates(fix: bool) -> list[tuple[str, list[str]]]:
    gates: list[tuple[str, list[str]]] = []
    if fix:
        gates += [
            ("black-fix", [PY, "-m", "black", "-q", "."]),
            ("ruff-fix", [PY, "-m", "ruff", "check", "--fix", "-q", "."]),
        ]
    gates += [
        ("black", [PY, "-m", "black", "--check", "-q", "."]),
        ("ruff", [PY, "-m", "ruff", "check", "."]),
        ("mypy", [PY, "-m", "mypy"]),
        ("pytest", [PY, "-m", "pytest"]),
        ("workflow", [PY, str(ROOT / "tools" / "validate_workflow.py")]),
    ]
    uv = shutil.which("uv")
    if uv:
        gates.append(("uv-lock", [uv, "lock", "--check"]))
    return gates


def main() -> int:
    parser = argparse.ArgumentParser(description="Run all quality gates.")
    parser.add_argument("--fix", action="store_true")
    ns = parser.parse_args()
    results: list[tuple[str, bool, float]] = []
    for name, cmd in _gates(ns.fix):
        print(f"== {name}: {' '.join(Path(c).name if c == PY else c for c in cmd)}", flush=True)
        start = time.monotonic()
        ok = subprocess.run(cmd, cwd=ROOT, check=False).returncode == 0
        results.append((name, ok, time.monotonic() - start))
    failed = [name for name, ok, _ in results if not ok]
    summary = ", ".join(f"{n}={'ok' if ok else 'FAIL'}" for n, ok, _ in results)
    verdict = "PASS" if not failed else "FAIL"
    print(f"CHECK RESULT: {verdict} ({len(results) - len(failed)}/{len(results)}) {summary}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
