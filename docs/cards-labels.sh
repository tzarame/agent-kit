#!/bin/bash
# The labels and the milestones of the cards (openspec/changes/work-cards, design W3 and W13), made in the
# repository given, or in the one of this clone. Safe to run again: a label there is set to the same, a milestone
# there is left.   bash docs/cards-labels.sh [OWNER/REPO]
set -u
repo=${1:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)} || exit 1
label() { gh label create "$1" --repo "$repo" --color "$2" --description "$3" --force >/dev/null && echo "label $1"; }
label model:haiku   c5def5 "A card for an agent on Haiku"
label model:sonnet  5319e7 "A card for an agent on Sonnet"
label model:opus    3b1d8f "A card for the strong model"
label card:cut      fbca04 "A stage not yet cut: the orchestrator cuts it itself, no worker"
label card:frame    0e8a16 "The types, signatures and tests of a module"
label card:fill     c2e0c6 "Fills a frame; may not change it"
label card:work     bfdadc "A card with no frame: done whole by one agent"
label reviewed      0e8a16 "The first review (a second Haiku session) passed"
label blocked       b60205 "Tried twice and failed; the reason is in a comment"
label mend          d93f0b "A card made from a failed test: the command and what it printed"
label change:kit-rust       ededed "Of the change kit-rust"
label change:kit-workbench  ededed "Of the change kit-workbench"
label change:work-cards     ededed "Of the change work-cards"
have=$(gh api "repos/$repo/milestones?state=all&per_page=100" --jq '.[].title') || exit 1
stage() {
  if grep -qxF "$1" <<<"$have"; then echo "milestone $1 (there)"; else
    gh api "repos/$repo/milestones" -f title="$1" -f description="$2" >/dev/null && echo "milestone $1"; fi; }
stage "Stage 0" "The build machine with Rust, CI on the runners ci, the labels and the card template"
stage "Stage 1" "One machine: kit serve, a page with live conversations, agents started as a stream with the kit's roles"
stage "Stage 2" "The cards on the page, given to agents and watched; the chain's view; the loop"
stage "Stage 3" "The kit ported to Rust, by the swarm"
stage "Stage 4" "Hosts, needs, Incus, profiles on the page, the catalogue, the terminal launch"
stage "Stage 5" "Every machine moved, Python removed"
