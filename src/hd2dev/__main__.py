"""``python -m hd2dev`` — local interoperability test harness.

Commands:
  doctor                     environment diagnostics (exit 1 on a failed requirement)
  command PROGRAM [-- ARGS]  print the launch command (dry run)
  launch PROGRAM [-- ARGS]   start PROGRAM in the background, logging to the log dir
  status PROGRAM             report whether a PROGRAM this harness started is running
  stop PROGRAM               stop a PROGRAM this harness started
  decode FILE...             show a recording's packets as named fields
PROGRAM is ``client`` (HD2.exe) or ``original-server`` (HD2DS.exe); ``--sabre`` selects the
Sabre Squadron executables.
"""

from __future__ import annotations

import argparse
import json
import logging
import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from hd2dev import decode, jsonlog
from hd2dev.doctor import Level, run_checks
from hd2dev.env import (
    EnvironmentProblem,
    RunnerKind,
    Settings,
    bottle_game_dir,
    load_settings,
    resolve_game_dir,
    resolve_runner,
)
from hd2dev.procs import (
    LaunchSpec,
    Program,
    build_launch,
    check_alive,
    executable_for,
    is_running,
    log_tail,
    recorded_pid,
    start,
    stop,
)

log = logging.getLogger("hd2dev")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hd2dev", description="HD2 local interoperability test harness"
    )
    parser.add_argument("--game-dir", help="original game directory (HD2_GAME_DIR)")
    parser.add_argument("--runner", choices=[k.value for k in RunnerKind], help="HD2_RUNNER")
    parser.add_argument("--bottle", help="CrossOver bottle name (HD2_CROSSOVER_BOTTLE)")
    parser.add_argument("--log-dir", help="log and PID-file directory (HD2_LOG_DIR)")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="environment diagnostics")
    doctor.add_argument("--json", action="store_true", help="machine-readable output")
    doctor.add_argument("--base-port", type=int, default=31567)

    for name in ("command", "launch"):
        p = sub.add_parser(name)
        p.add_argument("program", choices=[p.value for p in Program])
        p.add_argument("--sabre", action="store_true", help="Sabre Squadron executable")
        if name == "launch":
            p.add_argument(
                "--check-alive",
                type=float,
                default=0.0,
                metavar="SECONDS",
                help="fail (exit 3) if the process exits within SECONDS",
            )
    p = sub.add_parser("decode", help="show recorded packets as named fields")
    p.add_argument("files", nargs="+", type=Path, metavar="FILE", help="pcapng or text log")
    p.add_argument("--all", action="store_true", help="also states, probes, acknowledgements")
    p.add_argument("--summary", action="store_true", help="only count what is understood")
    p.add_argument("--sabre", action="store_true", help="recorded with Sabre Squadron")
    for name in ("status", "stop"):
        p = sub.add_parser(name)
        p.add_argument("program", choices=[p.value for p in Program])
    return parser


def _settings(ns: argparse.Namespace) -> Settings:
    return load_settings(
        game_dir=ns.game_dir, runner=ns.runner, crossover_bottle=ns.bottle, log_dir=ns.log_dir
    )


def _launch_spec(
    ns: argparse.Namespace, settings: Settings, program_args: Sequence[str]
) -> LaunchSpec:
    runner = resolve_runner(settings)
    bottle_game = bottle_game_dir(runner)
    game_dir = resolve_game_dir(settings, (bottle_game,) if bottle_game else ())
    exe = executable_for(game_dir, Program(ns.program), ns.sabre)
    return build_launch(runner, exe, program_args)


def _doctor(ns: argparse.Namespace, settings: Settings) -> int:
    checks = run_checks(settings, base_port=ns.base_port)
    if ns.json:
        print(json.dumps([c.as_dict() for c in checks], indent=2))
    else:
        for c in checks:
            print(f"[{c.level.value.upper():4}] {c.name}: {c.detail}")
    return 1 if any(c.level is Level.FAIL for c in checks) else 0


def main(argv: Sequence[str] | None = None) -> int:
    jsonlog.configure()
    args = list(sys.argv[1:] if argv is None else argv)
    # Everything after "--" is passed verbatim to the Windows program.
    split = args.index("--") if "--" in args else len(args)
    ns = _parser().parse_args(args[:split])
    program_args = args[split + 1 :]
    try:
        settings = _settings(ns)
        if ns.command == "doctor":
            return _doctor(ns, settings)
        if ns.command == "decode":
            try:
                game_dir: Path | None = resolve_game_dir(settings, ())
            except EnvironmentProblem:
                game_dir = None  # Enough for the default map.
            missed = decode.show(
                ns.files, game_dir, everything=ns.all, summary=ns.summary, sabre=ns.sabre
            )
            return 1 if missed else 0
        if ns.command == "status":
            pid = recorded_pid(settings.log_dir, ns.program)
            running = pid is not None and is_running(pid)
            log.info("status", extra={"program": ns.program, "pid": pid, "running": running})
            return 0 if running else 1
        if ns.command == "stop":
            stopped = stop(settings.log_dir, ns.program)
            log.info("stop", extra={"program": ns.program, "stopped": stopped})
            return 0 if stopped else 1
        spec = _launch_spec(ns, settings, program_args)
        if ns.command == "command":
            windows = sys.platform == "win32"
            print(subprocess.list2cmdline(spec.argv) if windows else shlex.join(spec.argv))
            return 0
        proc = start(spec, settings.log_dir, ns.program)
        log.info(
            "started",
            extra={
                "program": ns.program,
                "pid": proc.pid,
                "argv": list(spec.argv),
                "log": str(settings.log_dir / f"{ns.program}.log"),
            },
        )
        if ns.check_alive > 0:
            code = check_alive(proc, ns.check_alive)
            if code is not None:
                stop(settings.log_dir, ns.program)
                log.error(
                    "exited early",
                    extra={
                        "program": ns.program,
                        "exit_code": code,
                        "log_tail": log_tail(settings.log_dir, ns.program),
                    },
                )
                return 3
            log.info("alive", extra={"program": ns.program, "seconds": ns.check_alive})
        return 0
    except EnvironmentProblem as exc:
        log.error("environment problem", extra={"problem": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
