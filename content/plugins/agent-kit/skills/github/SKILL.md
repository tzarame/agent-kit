---
name: github
description: How to work with GitHub through `gh` - a branch, a pull request and its auto-merge, its checks, an issue, a comment, the App's identity. Use before you open or change a pull request or an issue, or when a check or a merge does not go as expected.
---
The rules of the session say what: a branch and a pull request for a task, auto-merge on, an issue only for what
cannot be done now. This is how.

The rules of the repository:
- The page of the rules of a GitHub repository comes from `repo-rules`: the hook gives it at the start of every
  session, the kit's, a built agent's and a worker's. Any session or worker may run `repo-rules` itself.
- Plan the pull requests by the page before the first commit: how many, and which paths go in which.
- A change that needs an approval the page names goes in a pull request of its own. Tell the owner early.
- Ask the owner early for what only he can do: a bypass, a tag, a rule that must change.
- When GitHub refuses what the page allows, run `repo-rules --fresh` and work by the new page: the copy may be old.
- A bypass is not a permission. The page gives the rule; a bypass is the owner's to allow.

A pull request:
- Look first for an open one of the branch or of the same subject, and add to it: `gh pr list --head BRANCH`,
  `gh pr list --search WORDS`.
- Open it last: when the task is done and the whole of the project's tests passed on this machine, with the
  command the project's CI runs. `gh pr create --title ... --body ...`; the body says what changed, how it was
  checked, and what was not checked.
- A push to a branch with no pull request starts no check, so push each step as you go. A push to a branch with
  an open pull request starts every check anew: after it is open, gather the mends, test them here, push once.
- What you found on the way and did not mend is listed in the body, or in a comment on it.

Auto-merge:
- Turn it on as you open the pull request: `gh pr merge N --auto --merge`. It merges when the required checks
  pass. Then go on with the next task; do not wait for the merge.
- The repository's rules refuse a push to `main` and a merge before the required checks. That is GitHub's to hold,
  not yours to try: a refusal there is not an error to mend.
- In a repository with no required check `--auto` merges at once. There turn it on only when the task is done and
  checked.
- When a required check fails by design and the owner must merge with his bypass, turn it off
  (`gh pr merge N --disable-auto`) and say so: with it on, his page shows no bypass.
- A pull request that changes what the owner reviews himself (for one, `.github/`) waits for him; say so. The page of `repo-rules` names those paths and who reviews them.
- When the command is refused to you (by the session's guard, or by GitHub), do not go round it: say in the pull
  request that auto-merge is off, and go on.

Checks:
- GitHub's checks are the final check. They are slow, and each run costs the owner's wait: never push to see
  whether a thing works. What can be run here is run here first, on every system you have at hand.
- Do not wait for the checks. With auto-merge on, go on with the next task; look at them when you are told one
  failed, or at the task's end.
- `gh pr checks N` shows them; `gh run view RUN --job JOB --log-failed` shows why one failed.
- A failed check is mended in the code. When it failed with no fault of the change (a network, a random name),
  say why in a comment; the App cannot run a job again, so push a commit to start the checks anew.

The state:
- You do not wait for a merge, so you do not know when it came: the owner merges, auto-merge merges, an issue is
  closed, and nothing tells you. What you remember of a pull request or an issue is its state when you last looked.
- Before you say that one is open, not merged, waits for the owner or blocks a step, and before you plan on it,
  ask: `gh pr view N --json state,mergedAt`, `gh pr list --state open`, `gh issue view N --json state`.
- After a merge your local `main` is old too: `git fetch`, then branch from `origin/main`.

An issue:
- Only for what cannot be done now: it needs the owner's decision or another role's work. What you can mend, mend
  in the same pull request.
- Look first for an open issue of the same subject and add a comment to it: `gh issue list --search WORDS`.
- Several findings of one page or one flow are one issue with a list, not an issue each.
- An idea for later is an issue with the label `idea`, where the repository has it.
- In a project that works by cards, a card is an issue of another kind: the skill `cards` has its rules.

The identity:
- With the App's key on the machine you act on GitHub as the kit's App, under one name on every machine. So when
  `$AGENT_KIT_MACHINE` is set, each pull request description, issue and comment ends with the line `From: ` and its
  value: the reader then knows whose machine it came from.
- The App may not push under `.github/workflows/`: give such a file's text to the owner to add.
- A bare `@name` in a text notifies that person. Write one only for a login you mean to notify.
