"""``python -m hd2dev`` — local interoperability test harness.

Commands:
  doctor                     environment diagnostics (exit 1 on a failed requirement)
  command PROGRAM [-- ARGS]  print the launch command (dry run)
  launch PROGRAM [-- ARGS]   start PROGRAM in the background, logging to the log dir
  stop PROGRAM               stop a PROGRAM this harness started
PROGRAM is ``client`` (HD2.exe) or ``original-server`` (HD2DS.exe); ``--sabre`` selects the
Sabre Squadron executables.
"""

from __future__ import annotations

import argparse
import json
import logging
import shlex
import sys
from collections.abc import Sequence

from hd2dev import jsonlog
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
from hd2dev.procs import LaunchSpec, Program, build_launch, executable_for, start, stop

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
    stop_p = sub.add_parser("stop")
    stop_p.add_argument("program", choices=[p.value for p in Program])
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
        if ns.command == "stop":
            stopped = stop(settings.log_dir, ns.program)
            log.info("stop", extra={"program": ns.program, "stopped": stopped})
            return 0 if stopped else 1
        spec = _launch_spec(ns, settings, program_args)
        if ns.command == "command":
            print(shlex.join(spec.argv))
            return 0
        pid = start(spec, settings.log_dir, ns.program)
        log.info(
            "started",
            extra={
                "program": ns.program,
                "pid": pid,
                "argv": list(spec.argv),
                "log": str(settings.log_dir / f"{ns.program}.log"),
            },
        )
        return 0
    except EnvironmentProblem as exc:
        log.error("environment problem", extra={"problem": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
