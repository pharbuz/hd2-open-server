---
name: hd2-pull-request
description: Put finished work of the HD2 server into develop, and develop into main, through GitHub pull requests with the gh CLI - branch, push, open, wait for CI, independent review, autonomous merge, clean up. Use when a task is committed and green, or when a set of tasks should reach main.
---

# From a commit to `develop` and `main`

Rules: `docs/workflows/lifecycle.md` §9. What needs the human: `AGENTS.md`, "Safety boundaries".

## Start

```bash
git fetch --prune origin
git switch -c feature/<id> origin/develop     # or bugfix/<id>; small letters, digits, - and .
```

## Into `develop`

1. `uv run python tools/check.py` is green, the work is committed. Look at `git diff --stat origin/develop...`: only this task, no
   game files, captures or personal data. The repository is public.
2. `git push -u origin feature/<id>`
3. `gh pr create --base develop --title "<area>: <what>" --body-file <file>`. The body: what and why, how it was verified (unit, replay,
   real client), what is left out. No more than the reader needs.
4. The `reviewer` role reviews `git diff origin/develop...<sha>` for one exact commit (`git rev-parse HEAD`). Write its
   verdict and the full commit into the pull request: `gh pr comment <number> --body-file <file>`.
   A review before the push counts if the commit is the same.
5. `gh pr checks <number> --watch --fail-fast`, in the background. Red: `gh run view <run> --log-failed`, mend the cause, never the check.
6. Merge with the script of the *base* branch, because the pull request may have changed its own copy:
   `git fetch origin && git show origin/develop:tools/merge_pr.py > <temporary file> && uv run python <temporary file> <number>
   --reviewed <sha>` (`origin/main:` for a release). Merged only if it prints `merged:`. It merges and deletes the branch, or says what is missing. `--human-approved` only after the human said yes to this pull request in chat.
7. `git switch develop`, `git pull --ff-only`.

`develop` moved: `git merge origin/develop` into the branch, gates, push, review of what the merge changed. Do not rebase
what is pushed.

## Into `main`

When lifecycle §9 says so: `gh pr create --base main --head develop`, the body lists the merged pull requests and the known limits.
The reviewer checks that the documents are true and that nothing is half done, not every line again. Then steps 4 to 6;
`develop` stays.

## Stop

`merge_pr.py` refuses twice for the same reason, or a budget is used up: leave the pull request open, blocker report in
`STATUS.md`, next task.
