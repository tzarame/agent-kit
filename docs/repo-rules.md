# repo-rules

`repo-rules` tells an agent the rules of the GitHub repository of the folder it works in: how a change reaches the
default branch, which checks and approvals it waits for, and what the agent may not do. It is the command
`content/plugins/agent-kit/bin/repo-rules`, and the decisions are in `openspec/changes/repo-rules/`.

## What it reads

It runs in a folder that is a git repository whose remote `origin` is on github.com. It reads GitHub with `gh api`,
and only reads: each call is a GET. It also reads the files of the default branch on `origin` with git (never the
working tree: an edit not yet pushed is not a rule). The parts it reads are:

- the repository's settings: the merge methods and auto-merge;
- the rules in force on the default branch, and the classic branch protection;
- the rules on tags, from the rulesets of the repository and its organisation;
- the code owners file, the workflows, the pull request and issue templates, and `CONTRIBUTING.md`;
- git's own rules of the repository: the hook ids of `.pre-commit-config.yaml`, the hooks in `.husky/`
  (`pre-commit`, `commit-msg`, `pre-push`), `lefthook.yml` or `lefthook.yaml`, the commitlint file, `.gitmessage`,
  and the patterns of the lines with `filter=lfs` in `.gitattributes`. These are read from the default branch on
  `origin`, as the files above are. The clone's own `core.hooksPath` and `user.signingkey` are read from its config;
- the token's rights, which GitHub gives with the repository.

## The page

With no option it prints a page: one line for each thing that follows for the agent's work here, 25 lines at most,
the last two always the same. A made-up repository, `acme/widgets`, with one pull request rule, one required check
and a ban on force-pushes, gives this page:

```
A change reaches main only by a pull request, with 1 approval, and no one approves their own pull request.
These checks must pass before a change merges: tests.
Nobody may force-push to the branch.
Merge methods allowed: merge commit, squash.
Auto-merge is not allowed.
Workflow tests runs on pull_request, push.
Fill in the pull request template: .github/pull_request_template.md.
Read CONTRIBUTING.md before a change.
Whether this token may bypass a rule is not known until tried: a bypass is the owner's to allow, never yours to take.
Whether this token may push a workflow file (.github/workflows/) is not known until tried: if it is refused, that change is the owner's to push.
```

A rule the kit does not know is said by its type's name, with the words that its meaning is not known to the kit.

## Where the repository differs from the kit

The kit's own default way of work is: a change reaches the default branch by a pull request; the pull request is
merged by a merge commit; commits are not signed; the history may hold merge commits; never a push by force; never
a deletion of the default branch. A line of the page that says the repository asks for something else ends with
` (differs from the kit's default)`, and the agent works by the page. The marked lines are:

- only squash is allowed: `Merge by squash: it is the only way this repository allows.` (and the same for only
  rebase: `Merge by rebase: ...`);
- no merge commit, but squash and rebase are: `A merge commit is not allowed: merge by squash or rebase.`;
- no rule asks for a pull request on the default branch and the token may push: `A push to BRANCH is allowed here;
  the kit still works by a branch and a pull request unless the owner says otherwise.`;
- the rule `required_signatures` is present: `Every commit must be signed.`;
- the rule `required_linear_history` is present: `The branch requires a linear history: no merge commits.`

No rule forbids a push by force: one line says so, not marked, and says not to push by force without the owner's
word. Without a rule for deletion, no line is said.

## The options

- `repo-rules --json` prints the data the page is made of, as one JSON object. A program, such as the orchestrator,
  reads this. It holds the same parts as the page, and a list `not_read` of the parts GitHub refused.
- `repo-rules --fresh` reads GitHub now, whatever the age of the copy, and writes the copy anew. It works with
  `--json` too.
- A wrong option is the only failure: exit code 2. Every other case exits 0, and what could not be read is said on
  stdout in one line.

## The copy

The last read is kept as `~/.cache/agent-kit/repo-rules/OWNER_REPO.json` (for example `acme_widgets.json`). A copy
younger than one day is used as it is, and GitHub is not asked. An older copy, or none, is read again. The whole
read may take 8 seconds; the variable `REPO_RULES_LIMIT` sets another number of seconds. When the read fails and a
copy exists, the old copy is printed with its age, such as "The rules were read 3 days ago; `repo-rules --fresh`
reads them now." With no copy and no answer from GitHub, one line says the rules were not read and names
`repo-rules --fresh`.

The copy holds no token and no header.

## What is said when a part cannot be read

A part GitHub refuses is named in `not_read`, and its one line says so, for example "The branch protection could not
be read: the token has no right to read it." The other parts are still printed. The parts are the settings, the
rules, the branch protection and the rules on tags. A 404 on the branch protection means "not protected", and a 404
on the rulesets means there are none; neither is a refusal.

When nothing can be read, one line says why: the folder is no git repository, the remote is missing or not on
GitHub, `gh` is not on the PATH, `gh` is not signed in (run `gh auth login`), or GitHub did not answer (no network,
or the time ran out).

## Which sessions get the page

The hook `scripts/session-repo-rules.sh` runs at the start of every session in such a folder, the kit's own, a built
agent's and a worker's too, and prints the page. It runs `repo-rules` with no option, under a 14-second limit. A
folder with no GitHub remote gets nothing. If the command does not answer in time, the session gets one line that
says so and names `repo-rules --fresh`. The hook never fails the session.

## What it never does

`repo-rules` never writes to GitHub, never changes a setting of the repository, and never prints a token or the
address of one. It runs no method other than GET on the API.

## Known limits

GitHub gives the list of rules by pages, and the command reads the first page only. The files (the code owners,
the workflows, the templates, `CONTRIBUTING.md`) are read from the clone's `origin/BRANCH` as it was last fetched.

A team in a rule is given by its number: GitHub's answer has no name.
