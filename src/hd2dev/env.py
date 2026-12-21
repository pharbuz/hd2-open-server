"""Platform detection, settings and discovery of the game directory and Windows runner.

Settings precedence: explicit overrides > environment variables > ``.hd2dev.toml`` >
discovery. Nothing machine-specific is hard-coded; the only built-in locations are the
vendor-default CrossOver install and bottle directories, both overridable.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tomllib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_FILE_NAME = ".hd2dev.toml"
# Repo-relative location of the local game installation (git-ignored, read-only).
REPO_GAME_DIR = REPO_ROOT / "game"
GAME_MARKERS = ("HD2.exe", "HD2DS.exe")
# Bounded depth when scanning a CrossOver bottle's drive_c for the game.
_BOTTLE_SCAN_DEPTH = 4


class EnvironmentProblem(Exception):
    """A required tool, file or setting is missing; ``hint`` tells the human how to fix it."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint

    def __str__(self) -> str:
        base = super().__str__()
        return f"{base} (hint: {self.hint})" if self.hint else base


class OsKind(StrEnum):
    WINDOWS = "windows"
    MACOS = "macos"
    LINUX = "linux"


class RunnerKind(StrEnum):
    NATIVE = "native"
    CROSSOVER = "crossover"
    WINE = "wine"


# CrossOver on macOS: the game fails at the Retina native mode ("Useful BackBuffer format not
# found") and starts inside a 1024x768 virtual desktop (verified 2026-12-21, CrossOver 26.3).
DEFAULT_VIRTUAL_DESKTOP: dict[RunnerKind, str] = {RunnerKind.CROSSOVER: "1024x768"}

DEFAULT_RUNNER: dict[OsKind, RunnerKind] = {
    OsKind.WINDOWS: RunnerKind.NATIVE,
    OsKind.MACOS: RunnerKind.CROSSOVER,
    OsKind.LINUX: RunnerKind.WINE,
}


def detect_os(platform: str = sys.platform) -> OsKind:
    if platform == "win32":
        return OsKind.WINDOWS
    if platform == "darwin":
        return OsKind.MACOS
    if platform.startswith("linux"):
        return OsKind.LINUX
    raise EnvironmentProblem(f"unsupported platform {platform!r}", "use Windows, macOS or Linux")


@dataclass(frozen=True)
class Settings:
    """User-configurable inputs. ``None`` means "discover"."""

    game_dir: Path | None = None
    runner: RunnerKind | None = None
    crossover_app: Path | None = None
    crossover_bottles_dir: Path | None = None
    crossover_bottle: str | None = None
    wine: str | None = None
    wine_prefix: Path | None = None
    virtual_desktop: str | None = None  # "WIDTHxHEIGHT" or "off"; None = runner default
    log_dir: Path = field(default_factory=lambda: REPO_ROOT / "logs")


# setting name -> environment variable
ENV_VARS: dict[str, str] = {
    "game_dir": "HD2_GAME_DIR",
    "runner": "HD2_RUNNER",
    "crossover_app": "HD2_CROSSOVER_APP",
    "crossover_bottles_dir": "HD2_CROSSOVER_BOTTLES_DIR",
    "crossover_bottle": "HD2_CROSSOVER_BOTTLE",
    "wine": "HD2_WINE",
    "wine_prefix": "WINEPREFIX",
    "virtual_desktop": "HD2_VIRTUAL_DESKTOP",
    "log_dir": "HD2_LOG_DIR",
}
_PATH_FIELDS = {"game_dir", "crossover_app", "crossover_bottles_dir", "wine_prefix", "log_dir"}


def _coerce(name: str, raw: str) -> object:
    if name == "runner":
        try:
            return RunnerKind(raw.strip().lower())
        except ValueError:
            choices = ", ".join(k.value for k in RunnerKind)
            raise EnvironmentProblem(f"invalid runner {raw!r}", f"use one of: {choices}") from None
    if name == "virtual_desktop":
        value = raw.strip().lower()
        if value != "off" and not re.fullmatch(r"[1-9][0-9]{2,4}x[1-9][0-9]{2,4}", value):
            raise EnvironmentProblem(
                f"invalid virtual desktop {raw!r}", "use WIDTHxHEIGHT (e.g. 1024x768) or off"
            )
        return value
    if name in _PATH_FIELDS:
        return Path(raw).expanduser()
    return raw


def read_config_file(path: Path) -> dict[str, str]:
    """Read the ``[hd2dev]`` table of a TOML file; unknown keys are rejected."""
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except tomllib.TOMLDecodeError as exc:
        raise EnvironmentProblem(f"{path}: invalid TOML: {exc}") from exc
    table = data.get("hd2dev", {})
    if not isinstance(table, dict):
        raise EnvironmentProblem(f"{path}: [hd2dev] must be a table")
    result: dict[str, str] = {}
    for key, value in table.items():
        if key not in ENV_VARS:
            raise EnvironmentProblem(
                f"{path}: unknown key {key!r}", f"known keys: {', '.join(sorted(ENV_VARS))}"
            )
        if not isinstance(value, str) or not value:
            raise EnvironmentProblem(f"{path}: {key} must be a non-empty string")
        result[key] = value
    return result


def load_settings(
    environ: Mapping[str, str] | None = None,
    config_file: Path | None = REPO_ROOT / CONFIG_FILE_NAME,
    **overrides: object,
) -> Settings:
    """Merge config file, environment and explicit (non-``None``) overrides."""
    env = os.environ if environ is None else environ
    raw: dict[str, str] = read_config_file(config_file) if config_file is not None else {}
    for name, var in ENV_VARS.items():
        value = env.get(var, "")
        if value:
            raw[name] = value
    values: dict[str, object] = {name: _coerce(name, value) for name, value in raw.items()}
    for name, override in overrides.items():
        if name not in ENV_VARS:
            raise TypeError(f"unknown setting {name!r}")
        if override is not None:
            values[name] = _coerce(name, override) if isinstance(override, str) else override
    return _build_settings(values)


def _opt_path(values: Mapping[str, object], name: str) -> Path | None:
    value = values.get(name)
    if value is None or isinstance(value, Path):
        return value
    raise TypeError(f"setting {name} must be a path, got {type(value).__name__}")


def _opt_str(values: Mapping[str, object], name: str) -> str | None:
    value = values.get(name)
    if value is None or isinstance(value, str):
        return value
    raise TypeError(f"setting {name} must be a string, got {type(value).__name__}")


def _build_settings(values: Mapping[str, object]) -> Settings:
    runner = values.get("runner")
    if runner is not None and not isinstance(runner, RunnerKind):
        raise TypeError("setting runner must be a RunnerKind")
    settings = Settings(
        game_dir=_opt_path(values, "game_dir"),
        runner=runner,
        crossover_app=_opt_path(values, "crossover_app"),
        crossover_bottles_dir=_opt_path(values, "crossover_bottles_dir"),
        crossover_bottle=_opt_str(values, "crossover_bottle"),
        wine=_opt_str(values, "wine"),
        wine_prefix=_opt_path(values, "wine_prefix"),
        virtual_desktop=_opt_str(values, "virtual_desktop"),
    )
    log_dir = _opt_path(values, "log_dir")
    return replace(settings, log_dir=log_dir) if log_dir is not None else settings


def is_game_dir(path: Path) -> bool:
    return any((path / marker).is_file() for marker in GAME_MARKERS)


def resolve_game_dir(settings: Settings, extra_candidates: tuple[Path, ...] = ()) -> Path:
    """Explicit setting, else the repo-relative copy, else extra candidates (e.g. a bottle)."""
    if settings.game_dir is not None:
        if not is_game_dir(settings.game_dir):
            raise EnvironmentProblem(
                f"HD2_GAME_DIR={settings.game_dir} does not contain {' or '.join(GAME_MARKERS)}"
            )
        return settings.game_dir
    for candidate in (REPO_GAME_DIR, *extra_candidates):
        if is_game_dir(candidate):
            return candidate
    raise EnvironmentProblem(
        "original game directory not found",
        "set HD2_GAME_DIR to the folder containing HD2.exe (read-only reference copy)",
    )


@dataclass(frozen=True)
class Runner:
    """A resolved way to execute Windows programs on this host."""

    kind: RunnerKind
    executable: Path | None = None  # wine binary; None for native
    bottle: str | None = None  # CrossOver only
    bottle_dir: Path | None = None  # CrossOver only
    wine_prefix: Path | None = None  # Wine only
    virtual_desktop: str | None = None  # Wine/CrossOver: run inside a WxH virtual desktop


def _walk_limited(root: Path, depth: int) -> Iterator[Path]:
    """Yield directories under ``root`` down to ``depth`` levels, ignoring unreadable ones."""
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        current, level = stack.pop()
        yield current
        if level >= depth:
            continue
        try:
            children = sorted(p for p in current.iterdir() if p.is_dir() and not p.is_symlink())
        except OSError:
            continue
        stack.extend((child, level + 1) for child in children)


def find_game_in_tree(root: Path, depth: int = _BOTTLE_SCAN_DEPTH) -> Path | None:
    for directory in _walk_limited(root, depth):
        if is_game_dir(directory):
            return directory
    return None


def default_crossover_apps(home: Path, system_root: Path = Path("/")) -> tuple[Path, ...]:
    return (
        system_root / "Applications" / "CrossOver.app",
        home / "Applications" / "CrossOver.app",
    )


def default_bottles_dir(home: Path) -> Path:
    return home / "Library" / "Application Support" / "CrossOver" / "Bottles"


def _resolve_crossover(settings: Settings, home: Path, system_root: Path) -> Runner:
    apps = (
        (settings.crossover_app,)
        if settings.crossover_app
        else default_crossover_apps(home, system_root)
    )
    wine: Path | None = None
    for app in apps:
        candidate = app / "Contents" / "SharedSupport" / "CrossOver" / "bin" / "wine"
        if candidate.is_file():
            wine = candidate
            break
    if wine is None:
        raise EnvironmentProblem(
            "CrossOver not found", "install CrossOver or set HD2_CROSSOVER_APP to CrossOver.app"
        )
    bottles_dir = settings.crossover_bottles_dir or default_bottles_dir(home)
    if settings.crossover_bottle:
        bottle_dir = bottles_dir / settings.crossover_bottle
        if not bottle_dir.is_dir():
            raise EnvironmentProblem(
                f"CrossOver bottle {settings.crossover_bottle!r} not found in {bottles_dir}"
            )
        return Runner(RunnerKind.CROSSOVER, wine, settings.crossover_bottle, bottle_dir)
    matches: list[Path] = []
    if bottles_dir.is_dir():
        for bottle_dir in sorted(p for p in bottles_dir.iterdir() if p.is_dir()):
            if find_game_in_tree(bottle_dir / "drive_c") is not None:
                matches.append(bottle_dir)
    if len(matches) != 1:
        found = ", ".join(repr(m.name) for m in matches) or "none"
        raise EnvironmentProblem(
            f"cannot choose a CrossOver bottle automatically (bottles with HD2.exe: {found})",
            "set HD2_CROSSOVER_BOTTLE to the bottle name",
        )
    return Runner(RunnerKind.CROSSOVER, wine, matches[0].name, matches[0])


def _resolve_wine(settings: Settings, which: Callable[[str], str | None]) -> Runner:
    wine = settings.wine or which("wine") or which("wine64")
    if wine is None:
        raise EnvironmentProblem("wine not found on PATH", "install Wine or set HD2_WINE")
    return Runner(RunnerKind.WINE, Path(wine), wine_prefix=settings.wine_prefix)


def _with_desktop(settings: Settings, runner: Runner) -> Runner:
    if runner.kind is RunnerKind.NATIVE:
        return runner
    desktop = settings.virtual_desktop or DEFAULT_VIRTUAL_DESKTOP.get(runner.kind)
    return replace(runner, virtual_desktop=None if desktop == "off" else desktop)


def resolve_runner(
    settings: Settings,
    os_kind: OsKind | None = None,
    home: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
    system_root: Path = Path("/"),
) -> Runner:
    """Resolve the runner; ``home``/``system_root``/``which`` are injectable for tests."""
    os_kind = os_kind or detect_os()
    kind = settings.runner or DEFAULT_RUNNER[os_kind]
    if kind is RunnerKind.NATIVE:
        if os_kind is not OsKind.WINDOWS:
            raise EnvironmentProblem("native runner requires Windows", "use crossover or wine")
        return Runner(RunnerKind.NATIVE)
    if kind is RunnerKind.CROSSOVER:
        if os_kind is not OsKind.MACOS:
            raise EnvironmentProblem("crossover runner is supported on macOS only")
        return _with_desktop(
            settings, _resolve_crossover(settings, home or Path.home(), system_root)
        )
    if os_kind is OsKind.WINDOWS:
        raise EnvironmentProblem("wine runner is not used on Windows", "use native")
    return _with_desktop(settings, _resolve_wine(settings, which))


def bottle_game_dir(runner: Runner) -> Path | None:
    if runner.bottle_dir is None:
        return None
    return find_game_in_tree(runner.bottle_dir / "drive_c")
