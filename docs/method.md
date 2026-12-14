# The method: how work goes from a talk to merged code

The kit's new system is built by this method, and the method is a part of the system: the workbench's view "Work"
and the module that gives the cards out do what this page says. The reasons, and what was rejected, are in
`openspec/changes/work-cards/design.md` (W1 to W14); when the two differ, mend this page in the same pull request
that changes the design. How one card is worked, for the agent that has it, is `docs/cards.md`.

## The idea

A dear model is used where a mistake costs most and the text is short; a cheap model does the long work, and can,
because the thinking was done before it and is written in its task. Each step gives the next one a document, never
a conversation, so a step can be measured, done again, or given to another model by itself.

## The chain

| Step | Who | Model to begin with | Takes | Gives |
|---|---|---|---|---|
| 1. Shaping | the role `spec`, in a chat with the owner | Fable | the owner's words | an OpenSpec change: why, the specs, the decisions, the tasks with a model each |
| 2. Approval | the owner | | the change's pull request | its merge |
| 3. Cutting | the orchestrator itself | the strong session | the merged change, the code | the cards, as issues |
| 4. Doing | a worker | the card's label | one card | the card's branch |
| 5. Review | a second worker for each card; a model above for the whole | Haiku; Haiku | the card's branch; then the group's branch and the change's spec | a pass, or findings |
| 6. Merge | auto-merge, on the required checks | | a reviewed pull request | the code in `main` |

The way back is as fixed as the way down. A card that failed twice goes up to the orchestrator. One that finds the
change unclear asks on the change and marks it `needs-decision`. Nobody lower fills a gap by a guess.

## A card

A card is a GitHub issue made from `.github/ISSUE_TEMPLATE/card.md`. It holds the whole task and the result
expected, because the worker is told nothing else:

- **Goal**: one sentence, what is there when it is done.
- **Files**: each file made or changed. Nothing else is touched.
- **Source**: what it is made from (a Python function, a requirement of a spec, a decision).
- **Frame**: the types, signatures and tests already in `main` that it fills, if any.
- **Done when**: the exact command and what it prints. A card without it is not ready.
- **Do not touch**: paths.
- **Lands in**: the group's branch `group/NAME`, or "its own pull request".
- **Blocked by**: the cards that must be in first.

The state is in labels, so that a program and a person read the same:

| Label | Says |
|---|---|
| `model:haiku`, `model:sonnet`, `model:opus` | which model does it |
| `card:cut`, `card:frame`, `card:fill`, `card:work` | its kind (below) |
| `worker:worker-NAME` | which worker role, by its whole name (`worker:worker-docs`); none means `worker-dev` |
| `change:NAME` | the OpenSpec change it belongs to |
| `ready` | nothing blocks it; it can be taken |
| `reviewed` | the first review passed |
| `blocked` | two tries failed; the reason is in a comment |
| `mend` | a card made from a failed test that is no one card's |
| `needs-decision` | waits for the owner's word |

The stage of the plan is the issue's milestone ("Stage 0" to "Stage 5"). `docs/cards-labels.sh` makes the labels
and the milestones.

One card is one branch `card/N-words`. A pull request is not a card but one whole thing: the orchestrator puts the cards
that make one (a frame with its fills) into a group, named in each card's "Lands in", with a branch `group/NAME`. A card's branch is merged into its group's after the first review, and the card is
closed and counted then. When the group is whole, the project's whole tests are run on its branch on the machine,
one more Haiku run reviews the branch against the change's spec once, and only then the one pull request is opened, with its auto-merge on. The one who opens it first reads the repository's rules by the page of `repo-rules` ([repo-rules.md](repo-rules.md)), to know which checks and approvals the pull request waits for. A card whole by itself has a pull request of its own. Nobody waits for a merge:
a worker ends with its card, and the next card is given out.

## The kinds of a card

- **cut**: a note of a stage not yet cut, taken by the orchestrator itself (`cards/run` starts no worker for it). Its result is the cards. Each stage not yet cut holds one such
  card from the first day, blocked by the stage before, so the next step of the plan is always an open issue and
  nothing is left to memory. A later stage is not cut ahead: the numbers of the stage before make its cards better.
- **frame**: the types, the signatures and the failing tests of a module, by a stronger model.
- **fill**: the code that makes a frame's tests pass, by a cheap model. A fill may not change its frame: not the
  tests, not the signatures, not the core's contracts. A check in CI holds it to the card's "Files".
- **work**: a card with no frame, done whole by one agent.

## Which model

A card is Haiku's unless a reason is written in the card. Sonnet after two failed Haiku tries, or for a choice
left in the card. Opus only for a frame that sets a contract several cards share, or after Sonnet failed. The
orchestrator cuts so that Haiku can do it: small cards, finished texts and commands, a frame with failing tests
before the fills. The count below shows when the cutting is at fault; the rule is changed by numbers, in the design.

For the one who cuts, two lessons:
- A decision that changes a card is written into the card's body (Files, Done when, Do not touch), not only in a
  comment: a worker stops, rightly, when the body and a comment disagree.
- Before a card is given out, check its text against the frame's tests it forbids to change, and the order of its
  own requirements against its own test case.

A worker's stop with `needs-decision` on a contradiction is the right behaviour and costs about a cent.

## The orchestrator

The orchestrator is a role (W18): a session that talks with the user, shapes the work and cuts it into cards
itself. Its hands are `cards/run`, the count and the labels: for a `ready` card it starts a worker of the card's
model and role in a worktree of the card's branch, with the card as the first message; when the run ends it looks
for the card's branch, counts the try, starts the review, sets `blocked` after two failed tries, writes the count.
It never merges. It reads the review's comment and the tests' output, the change itself only where they disagree
or it touches a hook, the settings, a prompt or access.

First a card is given by hand (the page's "give"); then by a loop, off by default, with the owner's limits:
the agents at once, the cards a day, the spend a day. Every step is a label or a comment on the issue, so a person
can take over in the middle.

Until the module exists, a strong session gives the cards out by these same rules.

## A worker

- One worker is one process, `claude -p`, for one card. It is not a subagent of another session: a subagent's
  compaction window cannot be set, and its cost cannot be read apart.
- Its whole task is the card and `docs/cards.md`.
- Until the kit's own stream runner is there, `cards/run N` starts it and `cards/run N --review` starts the first
  review: the role and the model by the card's labels, the plan the kit makes for that role, the worktree, the
  first message; then the try's count as one line. Its roles are `content/agents/worker-dev`, `worker-review`, on the shared text `content/agents/worker.md`.
- Its compaction window is 133000, so that the compaction comes at 100k of context (Claude Code compacts 33k
  before the window). A card whose run compacted was cut too large, and goes back to the orchestrator.
- It works in its own worktree, with permissions that ask nothing: nobody is there to answer. A question is a
  comment on the card and `needs-decision`, and the worker ends.
- The workers are a family of roles, one for a kind of work, each with only the skills and tools that work needs.
  All share one text: how a card is read, how its command is run before the pull request, what is never touched.
  `worker-dev` writes code and nothing else; `worker-review` does the first review. Another one is made when cards
  of its kind are there.

## The review

The first review of every card is a second Haiku worker that did not write it. It reads the pull request against
the card's "Done when", "Files" and "Do not touch", runs the card's command, and writes the result on the card: a comment and the label `reviewed`, or its findings. (GitHub's own "approve" is refused to it: both
workers act as the kit's App, which opened the pull request.)

This validation is the card's only review, whatever the card's model. The group gets one more Haiku review of its
branch against the change's spec, plus the project's whole tests. It is not skipped: it found five faults that
every card's review had passed.

## The machine first, GitHub last

Everything is made to work on the machine: a worker runs its card's command there, the first review runs it
again, and the project's whole tests are run on the group's branch before any pull request exists. GitHub's checks
are the final check, not the way to find out what is broken: they are slow, and each run costs a wait. So the pull
request is opened last and once; a mend after that is gathered, tested on the machine and pushed once; nobody
pushes to see whether a thing works, and nobody waits for the checks.

## A failure is mended, not reported

When a test fails (a card's command at the review, the whole tests on a group's branch, a check of GitHub), the
orchestrator sends someone to mend it and goes on with the other cards. It does not stop to tell the owner.

- A failure of one card's work is that card's next try: the finding is a comment on the card.
- A failure that is no one card's becomes a card with the label `mend`: the failed command, what it printed, the
  files it names; done when that command passes. A worker does it in the same branch.
- A mend of a line or two with a known cause may go to a subagent of the orchestrating session, or be made by it;
  what failed and what was changed is still written on the issue or the pull request.
- No test is changed to pass, and a refusal is not gone round. Only what needs the owner's decision waits for
  him, with `needs-decision`; the rest goes on.

## Two tries, then up

A try is one worker's run to a pushed branch whose first review passed. After two failed tries the card
gets `blocked` with what was tried, and is read by the model above: it mends the card (too large, a wrong frame)
or takes it under its own label. A card never goes back down unchanged.

## The count

At the merge a comment on the card gives: the model, the tries, the compactions, the tokens in and out and the
cost (from Langfuse, by the session), the minutes from `ready` to merged, the review's findings. Each step of the
chain is counted apart. These numbers, not a feeling, change which model does which kind of card, how large a
card is, and which review is kept.

## What is seen

The workbench's view "Work" shows each open change as a row of its steps: shaped, approved, cut, the cards done
of all, reviewed, merged; and under it the cards with their state, model and count.
