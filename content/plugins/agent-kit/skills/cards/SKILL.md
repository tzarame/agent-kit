---
name: cards
description: Work by cards - a change is shaped with the user, approved, cut into cards (GitHub issues with a label `card:...`), each done by one agent and reviewed by another. Use before you shape a change that will be cut, cut one into cards, take a card, review a card's pull request, or give cards out.
---
A dear model works where a mistake costs most and the text is short. A cheap model does the long work, and can,
because the thinking was done before it and is written in its task. Each step hands the next a document, never a
conversation.

The chain:
1. Shaping: the role `spec` with the user writes an OpenSpec change: why, the specs, the decisions, the tasks, each
   task with its model.
2. Approval: the user merges the change's pull request. Nothing is cut before that.
3. Cutting: the orchestrator makes the cards from the merged change and the code, itself; no role cuts for it.
4. Doing: a worker on the card's model does one card, in the card's branch.
5. Review: of each card by a second Haiku worker that did not write it; then of the whole group by one more Haiku
   run against the change's spec, with the project's whole tests.
6. Merge: by auto-merge, turned on only after the review of the whole.
The way back: a card that failed twice goes up to the orchestrator. One that finds the change unclear asks on the
change and sets `needs-decision`. Nobody lower fills a gap by a guess.

A card is an issue made from the repository's template `card`. It holds the whole task and the result expected: the
worker is told nothing else. Its parts:
- Goal: one sentence, what is there when it is done.
- Files: each file made or changed. Nothing else is touched.
- Source: what it is made from (a function, a requirement of a spec, a decision).
- Frame: the types, signatures and tests already in `main` that it fills, or none.
- Done when: the exact command and what it prints. A card without it is not ready.
- Do not touch: paths.
- Lands in: the group's branch `group/NAME`, or its own pull request.
- Blocked by: the cards that must be in first.

A pull request is one whole thing, not a card. The orchestrator puts the cards that make one (a frame with its fills)
into a group with a branch `group/NAME`. A card is worked in its own branch
`card/N-words`, from the group's; after its first review that branch is merged into the group's, and the card is
closed and counted. All of that is on this machine and in branches: no pull request and no check of GitHub. When
the group is whole, the project's whole tests are run on its branch here, a Haiku run reviews the branch once against the change's spec,
and only then its one pull request is opened, with auto-merge on: GitHub's checks are the final check. A card whole by itself has a pull request of its own. Nobody waits for a merge.

The labels are the state, read by a person and by a program alike:
- `model:haiku`, `model:sonnet`, `model:opus`: which model does it.
- `card:cut`, `card:frame`, `card:fill`, `card:work`: its kind.
- `worker:worker-NAME`: the worker's role by its whole name; none means `worker-dev`.
- `change:NAME`: its OpenSpec change. The stage of the plan is the issue's milestone.
- `mend`: a card made from a failed test that is no one card's.
- `ready`: nothing blocks it. `reviewed`: the first review passed. `blocked`: two tries failed, the reason is in a
  comment. `needs-decision`: waits for the user.

The kinds:
- cut: a note of a stage not yet cut, taken by the orchestrator itself; `cards/run` starts no worker for it. Its
  result is the cards and a comment that lists them. Each stage not yet cut holds one, blocked by the stage before. Do not cut a later stage ahead.
- frame: the types, the signatures and the failing tests of a module, by a stronger model.
- fill: the code that makes a frame's tests pass. It changes no test, no signature of its frame, no shared contract.
- work: a card with no frame, done whole.

When you cut:
- A card fits one run of its model with no compaction (100k of context for a worker). One that would not is two.
- No two cards that can be open at once name the same file.
- A card is Haiku's unless a reason is written in the card. Sonnet after two failed Haiku tries, or for a choice
  left in the card. Opus only for a frame that sets a contract several cards share, or after Sonnet failed.
- A decision that changes a card is written into the card's body (Files, Done when, Do not touch), not only in a
  comment: a worker stops, rightly, when the body and a comment disagree.
- Before a card is given out, check its text against the frame's tests it forbids to change, and the order of its
  own requirements against its own test case.
- Reading the code goes to your subagents on a cheap model; the decision how to cut is yours.

When you have a card:
- Read the whole card. The branch is `card/N-words`, from the branch the card lands in.
- Change only the card's "Files". Never what "Do not touch" names, never a test of your frame.
- Run the card's "Done when" command, push the branch, and write on the card what the command printed. You
  open no pull request, for a card of a group and for one that lands in `main` alike: the one who gave you the
  card does.
- A question is a comment on the card and the label `needs-decision`; then end. Do not guess, do not take another
  card: one run is one card.
- After a second failed try write what you tried and where it stopped, set `blocked`, and end.

When you review a card:
- You did not write it. Read its branch against the card's "Done when", "Files" and "Do not touch", and run the command.
- Write the result on the card: what you ran and what it printed, then the label `reviewed`, or the
  findings with file and line and no label.
- The validation of a card is a second Haiku run and is the card's only review. The group gets one more Haiku
  review against the change's spec, plus the whole tests; it is not skipped (it found five faults that every
  card's review passed).
- The orchestrator reads the review's comment and the tests' output, the change itself only where they disagree
  or it touches a hook, the settings, a prompt or access.
- A worker's stop with `needs-decision` on a contradiction is the right behaviour and costs about a cent.

When you give cards out (the orchestrator; a strong session until a program does it):
- Take a card with `ready` and no open pull request. Start one worker for it: one process of its own, on the model
  and role of its labels, in a worktree of its branch, with the card as its whole first message, permissions that
  ask nothing, and compaction at 100k of context. Where the project has the kit's `cards/run`, that is
  `cards/run N`, and `cards/run N --review` for the first review; each prints the try's count.
- When the run ends, look for the card's branch, count the try, start the review. After a passed review merge
  the card's branch into its group's, close the card with its count, and give the next one out: do not wait.
  For a card that lands in `main`, you open its pull request from the card's branch after the review.
- A failed test is yours to have mended, not to report: a card's own failure is its next try, with the finding as
  a comment on it; a failure that is no one card's (the whole tests on a group's branch, a check of GitHub) is a
  new card with the label `mend`, holding the command and what it printed, done by a worker in the same branch.
  A mend of a line or two with a known cause you may give to a subagent or make yourself; write what failed and
  what you changed. Never change a test to pass. Only what needs the owner's decision waits, as `needs-decision`.
- Besides that you decide nothing the rules do not say, you cut only as above, and nothing goes to `main` but by a pull
  request.
- Every step is a label or a comment on the issue, so that a person can take over in the middle.

At the merge a comment on the card gives its count: the model, the tries, the compactions, the tokens and the cost,
the time from `ready` to merged, the review's findings. Which model does which kind of card is changed by these
numbers.
