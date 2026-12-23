"""Merge a pull request with ``gh`` once everything the process asks for is there.

Usage: uv run python tools/merge_pr.py NUMBER --reviewed SHA [--human-approved] [--dry-run]
       uv run python tools/merge_pr.py --check-branches HEAD BASE

SHA is the full commit that the independent reviewer approved. Exit 0 when merged (or when it
could be); otherwise prints one ``refused:`` line per reason and exits 1.
Run the copy of the base branch, not the one that the pull request may have changed (skill
hd2-pull-request). Rules: docs/workflows/lifecycle.md, "Branches and pull requests".
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Collection, Mapping, Sequence
from typing import Any

WORK_BRANCH = re.compile(r"(feature|bugfix)/[a-z0-9]+([.-][a-z0-9]+)*")
# Jobs of .github/workflows/ci.yml that must have passed on the commit that is merged.
REQUIRED_CHECKS = frozenset(
    {"branches", "check (ubuntu-latest)", "check (macos-latest)", "check (windows-latest)"}
)
# What decides whether a merge is allowed, or what counts as green: a change needs the human's yes.
GUARDS = (
    ".agents/skills/hd2-pull-request/",
    ".claude/agents/",
    ".claude/settings.json",
    ".claude/skills/hd2-pull-request/",
    ".github/",
    "AGENTS.md",
    "CLAUDE.md",
    "docs/workflows/lifecycle.md",
    "pyproject.toml",
    "tests/conftest.py",
    "tests/dev/test_merge_pr.py",
    "tests/dev/test_workflow_config.py",
    "tools/check.py",
    "tools/merge_pr.py",
    "tools/validate_workflow.py",
)
_FIELDS = (
    "state,isDraft,isCrossRepository,mergeable,baseRefName,headRefName,headRefOid,"
    "statusCheckRollup,changedFiles"
)
_REPOSITORY = "repos/{owner}/{repo}"  # gh fills this in.


def branch_error(head: str, base: str) -> str | None:
    """Say why a branch may not go into another one, or return ``None``."""
    if base == "develop":
        return None if WORK_BRANCH.fullmatch(head) else f"{head}: not feature/<id> or bugfix/<id>"
    if base == "main":
        return None if head == "develop" else f"{head}: only develop goes into main"
    return f"{base}: pull requests go into develop, or from develop into main"


def refusals(
    pull: Mapping[str, Any],
    files: Collection[str],
    reviewed: str,
    *,
    behind: int = 0,
    human_approved: bool,
) -> list[str]:
    """Return every reason not to merge the pull request that ``gh`` describes.

    ``behind`` counts the commits of the base branch that the pull request was not tested with.
    """
    found = []
    if pull["state"] != "OPEN" or pull["isDraft"]:
        found.append("the pull request is closed or a draft")
    if pull["isCrossRepository"]:
        found.append("it comes from a fork: only the human merges those")
    if error := branch_error(pull["headRefName"], pull["baseRefName"]):
        found.append(error)
    if pull["headRefOid"] != reviewed:
        found.append(f"reviewed {reviewed}, but the newest commit is {pull['headRefOid']}")
    if pull["mergeable"] != "MERGEABLE":
        found.append(f"GitHub says {pull['mergeable']}: update the branch, or ask again shortly")
    results: dict[str, set[str]] = {}
    for check in pull["statusCheckRollup"]:
        name = check.get("name") or check.get("context") or "?"
        result = check.get("conclusion") or check.get("state") or check.get("status") or "?"
        results.setdefault(name, set()).add(result)
    for name in sorted(REQUIRED_CHECKS - results.keys()):
        found.append(f"check {name!r} has not run")
    for name, got in sorted(results.items()):
        allowed = {"SUCCESS"} if name in REQUIRED_CHECKS else {"SUCCESS", "NEUTRAL", "SKIPPED"}
        if not got <= allowed:
            found.append(f"check {name!r}: {', '.join(sorted(got))}")
    if pull["baseRefName"] == "main":
        return found  # Its files were judged on their way into develop.
    if behind:
        found.append(f"{behind} commits of develop are missing: merge it into the branch")
    if len(files) < pull["changedFiles"]:
        found.append("GitHub does not list all changed files")
    guards = sorted(name for name in files if name.startswith(GUARDS))
    if guards and not human_approved:
        found.append(f"changes the guards {guards}: ask the human, then --human-approved")
    return found


def _gh(*arguments: str) -> str:
    return subprocess.run(
        ["gh", *arguments], check=True, stdout=subprocess.PIPE, encoding="utf-8"
    ).stdout


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Merge a reviewed pull request.")
    parser.add_argument("number", type=int, nargs="?")
    parser.add_argument("--reviewed", metavar="SHA")
    parser.add_argument("--human-approved", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check-branches", nargs=2, metavar=("HEAD", "BASE"))
    options = parser.parse_args(arguments)
    if options.check_branches:
        error = branch_error(*options.check_branches)
        print(f"refused: {error}" if error else "branches: OK")
        return 1 if error else 0
    if options.number is None or not options.reviewed:
        parser.error("NUMBER and --reviewed are required")

    number = str(options.number)
    try:
        pull = json.loads(_gh("pr", "view", number, "--json", _FIELDS))
        files, behind = [], 0
        if pull["baseRefName"] != "main":
            names = ".[] | .filename, (.previous_filename // empty)"
            path = f"{_REPOSITORY}/pulls/{number}/files"
            files = _gh("api", "--paginate", path, "--jq", names).splitlines()
            path = f"{_REPOSITORY}/compare/{pull['baseRefName']}...{pull['headRefOid']}"
            behind = int(_gh("api", path, "--jq", ".behind_by"))
        found = refusals(
            pull, files, options.reviewed, behind=behind, human_approved=options.human_approved
        )
        for reason in found:
            print(f"refused: {reason}")
        if found or options.dry_run:
            print(f"merge: {'refused' if found else 'would be allowed'}")
            return 1 if found else 0
        # GitHub itself refuses if a commit came after the checks above.
        _gh("pr", "merge", number, "--merge", "--match-head-commit", options.reviewed)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"refused: gh failed: {error}")
        return 1
    head = pull["headRefName"]
    print(f"merged: {head} into {pull['baseRefName']} at {options.reviewed}")
    if WORK_BRANCH.fullmatch(head):
        try:  # Not with --delete-branch: that also switches the branch of the local folder.
            _gh("api", "-X", "DELETE", f"{_REPOSITORY}/git/refs/heads/{head}")
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"note: the branch {head} was not deleted: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
