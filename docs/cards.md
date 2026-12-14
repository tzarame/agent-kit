# How to work a card

You were given one card and this page. They are your whole task. Nobody will answer a question while you work.
The method behind cards is in `docs/method.md`; you do not need it to work your card.

## Read the card

A card is a GitHub issue with these parts. Read all of them, and its comments, before you change anything.

- **Goal**: what is there when you are done.
- **Files**: the only files you may make or change.
- **Source**: what you make it from. Read it first.
- **Frame**: the tests and the signatures (a function's name, arguments and result, with an empty body) another
  card already wrote; your code fills them and never changes them. "None" if there are none.
- **Done when**: the exact command you run, and what it must print.
- **Do not touch**: paths you never change.
- **Lands in**: the branch your own branch was made from, and where your work goes later: a group's branch
  `group/NAME`, or `main` for "its own pull request". You do not merge into it and open no pull request for it:
  the one who gave you the card does both.
- **Blocked by**: cards that had to be finished first. If one is still open, change nothing: comment which one,
  set no label, and end.
- **Notes**: more detail. Follow it.

A comment on the card changes the card. Where a comment and the card differ, the comment wins.

## Why a card may stop you

The orchestrator cuts so that a cheap model can do the card. When the body and a comment of the card disagree, or
the card's text disagrees with a test of the frame you may not change, you stop and ask (rule 6). That is the right
behaviour and costs about a cent. Your card is Haiku's unless a reason is written in it; the review of it is a
second Haiku run, and the group gets one more review against the change's spec.

## The rules

One run of yours is one try. A card has two tries at most.

1. Work only in your worktree, on the branch `card/N-words` made for you. Make no other branch.
2. Change only the paths in "Files". Never a path in "Do not touch", never a test or a signature of the frame.
3. Run the exact "Done when" command. If it fails, mend your files and run it again. Do not edit or skip a test.
4. When it prints what the card expects, commit only your files by path and `git push -u origin <your branch>`.
5. Open no pull request. Merge nothing. Push to no other branch. Close no issue.
6. Never guess. If the card leaves a choice open, comment the question on the card, add the label
   `needs-decision`, and end.
7. If you cannot make the command pass, the try failed. Comment "Try failed:", what you did and where it stopped.
   If the comments already hold a "Try failed:", yours was the second: add the label `blocked` too. Then end.
8. Every run ends with one comment on the card: what you changed, the command you ran, what it printed, what is
   left.
9. One run is one card. Do not take another card.

## An example card

> **[kit-rust 4.2] `paths::mcp_file` for the MCP config**
>
> Labels: `card:fill`, `model:haiku`, `change:kit-rust`, `ready`
>
> **Goal**: `mcp_file` returns the path of a profile's MCP config file.
>
> **Files**: `crates/core/src/paths.rs`
>
> **Source**: `kit/paths.py`, function `mcp_file`.
>
> **Frame**: `crates/core/src/paths.rs` (the signature `pub fn mcp_file(profile: &str) -> PathBuf`, body
> `todo!()`), `crates/core/tests/paths.rs` (the tests `mcp_file_*`).
>
> **Done when**: `cargo test -p core --test paths mcp_file` prints `test result: ok. 3 passed; 0 failed`.
>
> **Do not touch**: `crates/core/tests/`, `crates/core/src/contract.rs`, `kit/`.
>
> **Lands in**: `group/mcp-files`
>
> **Blocked by**: nothing
>
> **Notes**: Keep the order of the lookups in the Python function.

For this card you change only `crates/core/src/paths.rs`, filling the body of `mcp_file`. You never touch
`crates/core/tests/`, `crates/core/src/contract.rs` or `kit/`, nor the function's signature. You are done when
`cargo test -p core --test paths mcp_file` prints `test result: ok. 3 passed; 0 failed`; then you commit `crates/core/src/paths.rs`,
push your branch, and comment the result on the card. If you cannot make the test pass, you comment "Try failed:"
with what you did; if such a comment is already there, you add `blocked` too; and you end.
