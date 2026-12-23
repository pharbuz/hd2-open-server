# ADR 0004: agents open and merge pull requests by themselves

Date: 2026-12-23. Status: accepted (user decision).

## Context

Until now every commit went to a local `main`, and a human pushed. The user wants `develop` between the work and `main`, pull requests from
`feature/*` and `bugfix/*` into `develop` and from `develop` into `main`, merged by the agent with `gh`, and deletion allowed.
The CI had been red on every push that was looked at, because three tests depended on the machine; nobody had seen it.

## What others do (read on 2026-12-23)

- Most keep the last decision with a human, and advise to start with few autonomous merges and to record, for each one, the
  rule, the checks and the commit [Red Hat].
- Merge exactly the commit that was reviewed: name its SHA, so that a later push makes the merge fail [WorkOS, `gh pr merge --help`].
- Weakening the CI is a blocker; so is text from outside that reaches a shell or a model with rights [GitHub].
- Short branches and small pull requests suit agents better than a standing `develop` [several, opinions]. `develop` is the user's choice;
  tasks of one commit or a few keep the branches short.

## Decision

- Lifecycle §9 and the skill `hd2-pull-request`. One script, `tools/merge_pr.py`, decides; the CI checks the branch names too.
- Fully autonomous, except changes to the guards themselves: whoever may change the gate and merge has no gate.
- Pull requests of forks are never merged by an agent: the repository is public.
- An agent cannot approve its own pull request on GitHub (one account), so the review is a comment with the commit, and the script
  takes the reviewer's commit as an argument. It cannot check that the review took place: that stays a rule.
- Merge commits instead of squash, because squashing `develop` into `main` makes the two histories part.
- Deletion: what git or the agent can bring back is free, the rest is protected (`AGENTS.md`).

## Limits

- Whoever runs the script can also run `gh pr merge` or a changed copy: it guards against mistakes, not against bad will.
- The user's `gh` login may do far more than this process needs, up to deleting repositories. A fine-grained token for this one repository
  (contents, pull requests: write; actions: read) would be safer.
- Without branch protection on GitHub, `main` and `develop` are protected by rules and by the script only.

## Sources

- https://github.blog/ai-and-ml/generative-ai/agent-pull-requests-are-everywhere-heres-how-to-review-them/
- https://www.redhat.com/en/blog/when-coding-agents-outpace-code-review-framework-earned-autonomy
- https://workos.com/blog/ai-coding-agent-github-merge-policies
- https://code.claude.com/docs/en/permissions
- https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/automatically-merging-a-pull-request (found, not read)
