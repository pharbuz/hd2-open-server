"""Environment diagnostics: what is available on this host, with actionable hints."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from hd2dev.env import (
    REPO_ROOT,
    EnvironmentProblem,
    OsKind,
    Settings,
    bottle_game_dir,
    detect_os,
    resolve_game_dir,
    resolve_runner,
)
from hd2dev.procs import check_udp_ports

REQUIRED_PYTHON = (3, 15)
# Server ports relative to the DP8 base port: DP8, game session, QR2/query.
PORT_OFFSETS = (0, 1, 3)


class Level(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class Check:
    name: str
    level: Level
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"name": self.name, "level": self.level.value, "detail": self.detail}


def foreign_venv(venv_dir: Path, os_kind: OsKind) -> str | None:
    """Detect a virtualenv created on another OS (e.g. a Windows .venv copied to macOS)."""
    cfg = venv_dir / "pyvenv.cfg"
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    home = next(
        (
            line.split("=", 1)[1].strip()
            for line in text.splitlines()
            if "=" in line and line.split("=", 1)[0].strip() == "home"
        ),
        "",
    )
    windows_home = len(home) > 2 and home[1] == ":"
    if windows_home != (os_kind is OsKind.WINDOWS):
        return f"{venv_dir.name} was created on another OS (home = {home})"
    return None


def run_checks(
    settings: Settings,
    base_port: int = 31567,
    host: str = "0.0.0.0",
    which: Callable[[str], str | None] = shutil.which,
) -> list[Check]:
    checks: list[Check] = []
    os_kind = detect_os()
    checks.append(Check("platform", Level.OK, f"{os_kind.value} ({sys.platform})"))

    version = sys.version_info[:2]
    checks.append(
        Check(
            "python",
            Level.OK if version >= REQUIRED_PYTHON else Level.FAIL,
            f"{sys.version.split()[0]} (required >= {'.'.join(map(str, REQUIRED_PYTHON))})",
        )
    )
    uv = which("uv")
    checks.append(Check("uv", Level.OK if uv else Level.FAIL, uv or "not on PATH"))

    problem = foreign_venv(REPO_ROOT / ".venv", os_kind)
    if problem:
        checks.append(
            Check("venv", Level.WARN, f"{problem}; recreate it: remove .venv, then `uv sync`")
        )

    tshark = which("tshark")
    checks.append(
        Check("tshark", Level.OK if tshark else Level.WARN, tshark or "not found (captures)")
    )

    runner_bottle_game: Path | None = None
    try:
        runner = resolve_runner(settings, os_kind, which=which)
        where = runner.bottle or (str(runner.executable) if runner.executable else "")
        checks.append(Check("runner", Level.OK, f"{runner.kind.value} {where}".strip()))
        runner_bottle_game = bottle_game_dir(runner)
    except EnvironmentProblem as exc:
        checks.append(Check("runner", Level.WARN, str(exc)))

    try:
        extra = (runner_bottle_game,) if runner_bottle_game else ()
        game_dir = resolve_game_dir(settings, extra)
        checks.append(Check("game_dir", Level.OK, str(game_dir)))
    except EnvironmentProblem as exc:
        checks.append(Check("game_dir", Level.WARN, f"{exc} — only needed for interop tests"))

    for status in check_udp_ports(host, [base_port + off for off in PORT_OFFSETS]):
        checks.append(
            Check(
                f"udp/{status.port}",
                Level.OK if status.free else Level.WARN,
                "free" if status.free else f"in use ({status.detail})",
            )
        )
    return checks
