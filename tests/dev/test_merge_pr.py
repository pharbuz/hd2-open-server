"""The rules under which an agent may merge a pull request by itself."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import merge_pr  # noqa: E402  (tools/ is not a package)

SHA = "a" * 40


def _pull(**changes: Any) -> dict[str, Any]:
    checks = [{"name": name, "conclusion": "SUCCESS"} for name in merge_pr.REQUIRED_CHECKS]
    return {
        "state": "OPEN",
        "isDraft": False,
        "isCrossRepository": False,
        "mergeable": "MERGEABLE",
        "baseRefName": "develop",
        "headRefName": "feature/b20-split-tests",
        "headRefOid": SHA,
        "statusCheckRollup": checks,
        **changes,
    }


@pytest.mark.parametrize(
    ("head", "base", "allowed"),
    [
        ("feature/b20", "develop", True),
        ("bugfix/mine-under-gunner", "develop", True),
        ("develop", "main", True),
        ("feature/b20", "main", False),
        ("bugfix/b20", "main", False),
        ("main", "develop", False),
        ("task/b20", "develop", False),
        ("feature/", "develop", False),
        ("feature/b20", "feature/b19", False),
    ],
)
def test_where_branches_go(head: str, base: str, allowed: bool) -> None:
    assert (merge_pr.branch_error(head, base) is None) is allowed
    assert merge_pr.main(["--check-branches", head, base]) == (not allowed)


def test_reviewed_green_pull_request_is_merged() -> None:
    assert merge_pr.refusals(_pull(), ["src/x.py"], SHA, human_approved=False) == []


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"state": "MERGED"}, "closed"),
        ({"isDraft": True}, "draft"),
        ({"isCrossRepository": True}, "fork"),
        ({"headRefOid": "b" * 40}, "newest commit"),
        ({"mergeable": "CONFLICTING"}, "CONFLICTING"),
        ({"mergeable": "UNKNOWN"}, "UNKNOWN"),
        ({"baseRefName": "main"}, "only develop"),
        ({"statusCheckRollup": []}, "has not run"),
    ],
)
def test_anything_missing_stops_the_merge(changes: dict[str, Any], reason: str) -> None:
    found = merge_pr.refusals(_pull(**changes), [], SHA, human_approved=True)
    assert any(reason in line for line in found)


@pytest.mark.parametrize("result", ["FAILURE", "SKIPPED", "CANCELLED", ""])
def test_a_required_check_must_have_passed_every_time(result: str) -> None:
    pull = _pull()
    pull["statusCheckRollup"].append(
        {"name": "check (macos-latest)", "conclusion": result, "status": "IN_PROGRESS"}
    )
    assert merge_pr.refusals(pull, [], SHA, human_approved=True)


def test_guards_need_the_human() -> None:
    for name in (".github/workflows/ci.yml", ".claude/settings.json", "tools/check.py"):
        assert merge_pr.refusals(_pull(), [name], SHA, human_approved=False)
        assert not merge_pr.refusals(_pull(), [name], SHA, human_approved=True)
        release = _pull(headRefName="develop", baseRefName="main")
        assert not merge_pr.refusals(release, [name], SHA, human_approved=False)


@pytest.mark.parametrize("head", ["feature/x", "develop"])
def test_merge_names_the_reviewed_commit(monkeypatch: pytest.MonkeyPatch, head: str) -> None:
    calls: list[tuple[str, ...]] = []
    pull = _pull(headRefName=head, baseRefName="main" if head == "develop" else "develop")

    def gh(*arguments: str) -> str:
        calls.append(arguments)
        return json.dumps(pull) if arguments[1] == "view" else ""

    monkeypatch.setattr(merge_pr, "_gh", gh)
    assert merge_pr.main(["7", "--reviewed", SHA, "--dry-run"]) == 0
    assert [call[1] for call in calls] == ["view", "diff"]
    assert merge_pr.main(["7", "--reviewed", SHA]) == 0
    assert calls[-1][:6] == ("pr", "merge", "7", "--merge", "--match-head-commit", SHA)
    assert ("--delete-branch" in calls[-1]) is (head != "develop")
    count = len(calls)
    assert merge_pr.main(["7", "--reviewed", "b" * 40]) == 1
    assert [call[1] for call in calls[count:]] == ["view", "diff"]


def test_failing_gh_is_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    def gh(*arguments: str) -> str:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(merge_pr, "_gh", gh)
    assert merge_pr.main(["7", "--reviewed", SHA]) == 1


def test_required_checks_are_the_jobs_of_the_ci() -> None:
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    systems = re.search(r"os: \[(.*)\]", text)
    assert systems and "\n  branches:\n" in text and "\n  check:\n" in text
    names = {f"check ({name.strip()})" for name in systems[1].split(",")}
    assert names | {"branches"} == merge_pr.REQUIRED_CHECKS
