#!/usr/bin/env bash
# tests/publish-public.test.sh - tests of .github/publish-public.sh, the release to the public repository.
# Two bare repositories in a temp folder stand for the private and the public one; the private one is a small kit
# of its own with the repository's real tools in .github. Skipped where the tools are absent (the public version).
# Exit 0 when every case passes.
REPO=$(cd "$(dirname "$0")/.." && pwd -P)
[ -f "$REPO/.github/publish-public.sh" ] || { echo "skip: no .github/publish-public.sh here"; exit 0; }
T=$(mktemp -d) || exit 1
T=$(cd "$T" && pwd -P)
trap 'rm -rf "$T"' EXIT
export HOME="$T/home" TMPDIR="$T/tmp" GIT_CONFIG_NOSYSTEM=1 AGENT_KIT_YES=1 NO_COLOR=1
mkdir -p "$HOME" "$TMPDIR"
git config --global user.name tester; git config --global user.email tester@localhost
git config --global init.defaultBranch main; git config --global advice.detachedHead false
PASS=0 FAIL=0
ok() { PASS=$((PASS+1)); echo "ok   $1"; }
no() { FAIL=$((FAIL+1)); echo "FAIL $1"; [ -n "${2:-}" ] && printf '     %s\n' "$2"; }
is() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1" "got: $2; wanted: $3"; fi; }
has() { case $2 in *"$3"*) ok "$1" ;; *) no "$1" "no '$3' in: $2" ;; esac; }

# the private repository: a kit small enough to test in a moment
W="$T/work"; PRIV="$T/private.git"; PUBR="$T/public.git"
git init -q --bare "$PRIV"; git init -q --bare "$PUBR"
git clone -q "$PRIV" "$W" 2>/dev/null
mkdir -p "$W"/{bin,kit,cards,content,install,dashboard,centre,docs,tests,.claude-plugin,.github,openspec}
cp "$REPO"/.github/{publish-public.sh,export-public.sh,privacy-scan.py,privacy-allow.txt} "$W/.github/"
for d in bin kit cards install dashboard centre docs .claude-plugin; do echo "$d" > "$W/$d/file"; done
printf '#!/bin/sh\nexit 0\n' > "$W/content/build"; chmod +x "$W/content/build"
printf 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n' > "$W/tests/test_a.py"
printf '#!/bin/sh\nexit 0\n' > "$W/tests/a.test.sh"
printf '#!/bin/sh\necho "skip: nothing to test here"\n' > "$W/tests/b.test.sh"
echo "the kit is a clone of https://github.com/someone/agent-kit" > "$W/README.md"; echo licence > "$W/LICENSE"; printf "__pycache__/\n*.tmp\n" > "$W/.gitignore"; echo kept > "$W/kit/keep.tmp"
echo plan > "$W/openspec/plan.md"; echo old > "$W/kit/old"
commit() { git -C "$W" add -A -f && git -C "$W" commit -q -m "$1" && git -C "$W" push -q origin main 2>/dev/null; }
tag() { git -C "$W" tag "$1" && git -C "$W" push -q origin "$1" 2>/dev/null; }
commit one; tag v1.0.0

# the public repository as it is before the first release: one commit, no tag
git clone -q "$PUBR" "$T/seed" 2>/dev/null; echo first > "$T/seed/README.md"; echo gone > "$T/seed/left-the-kit"
git -C "$T/seed" add -A; git -C "$T/seed" commit -q -m first; git -C "$T/seed" push -q origin main 2>/dev/null
# two machines that installed it: one on main, one on no branch
git clone -q "$PUBR" "$T/onmain" 2>/dev/null
git clone -q "$PUBR" "$T/ontag" 2>/dev/null; git -C "$T/ontag" checkout -q --detach

git config --global url."$PUBR".insteadOf https://github.com/someone/agent-kit
git config --global user.email owner@localhost; git config --global user.name owner
export GIT_AUTHOR_NAME=owner GIT_AUTHOR_EMAIL=owner@localhost GIT_COMMITTER_NAME=owner GIT_COMMITTER_EMAIL=owner@localhost
go() { OUT=$(PUBLIC_REPO="$PUBR" bash "$W/.github/publish-public.sh" "$@" 2>&1); RC=$?; }
pub() { git -C "$PUBR" "$@"; }
state() { pub for-each-ref --format='%(refname) %(objectname)'; }

BEFORE=$(state)
go; is "no tag: usage" "$RC" 2
go main; is "a word that is not vX.Y.Z" "$RC" 3
go v9.9.9; is "a tag the private repository has not" "$RC" 3

OUT=$(bash "$W/.github/publish-public.sh" v1.0.0 2>&1); RC=$?   # the address from the README
is "without --push: success" "$RC" 0
is "without --push: the public repository is as it was" "$(state)" "$BEFORE"
has "without --push: the versions" "$OUT" "no release -> v1.0.0"
has "without --push: the folder" "$OUT" "prepared in $TMPDIR/"
has "without --push: a changed file" "$OUT" "kit/file"
has "the tests' numbers" "$OUT" "1 run, 0 skipped, 1 scripts and 1 skipped"
PREP=$(printf '%s\n' "$OUT" | sed -n 's/.*prepared in \(.*\); nothing is pushed.*/\1/p')
is "the prepared commit is by the kit, not by the working copy's owner" "$(git -C "$PREP" log -1 --format='%an <%ae> %cn <%ce>')" "agent-kit <agent-kit@localhost> agent-kit <agent-kit@localhost>"
has "no list of the machine's own words: said" "$OUT" "privacy-deny.txt"

go v1.0.0 --push
is "the first release: success" "$RC" 0
is "the tag is on the public main" "$(pub rev-parse v1.0.0)" "$(pub rev-parse main)"
is "one commit on top" "$(pub rev-list --count main)" 2
is "its message" "$(pub log -1 --format=%s main)" "agent-kit v1.0.0"
is "its author is not the working copy's owner" "$(pub log --format='%an %ae %cn %ce' main -1 | grep -c owner)" 0
is "the folders of the runs that pushed or refused are gone" "$(ls "$TMPDIR" | wc -l)" 1
is "a folder not in the list is not published" "$(pub ls-tree -r --name-only main | grep -c -E '^(openspec|\.github)/')" 0
is "a file that was public and is not in the kit is taken out" "$(pub ls-tree -r --name-only main | grep -c left-the-kit)" 0
is "the kit's files are there" "$(pub show main:kit/file)" kit
is "a file the export's own .gitignore names is published too" "$(pub show main:kit/keep.tmp)" kept
is "a file's mode is kept" "$(pub ls-tree main content/build | cut -c1-6)" 100755

# the two machines update by the kit's own function
upd() { ( REPO_ROOT=$1; . "$REPO/install/common.sh"; repo_update ) >/dev/null 2>&1; }
upd "$T/onmain"; is "a clone on main moves by a fast-forward" "$(git -C "$T/onmain" rev-parse HEAD)" "$(pub rev-parse main)"
is "and says the version" "$(git -C "$T/onmain" describe --tags)" v1.0.0
upd "$T/ontag"; is "a clone on no branch moves to the tag" "$(git -C "$T/ontag" rev-parse HEAD)" "$(pub rev-parse v1.0.0)"

BEFORE=$(state)
go v1.0.0 --push; is "the same version again: refused" "$RC" 5
has "both versions named" "$OUT" "v1.0.0 is not above the public one, v1.0.0"

# the same content under a higher tag
git -C "$W" commit -q --allow-empty -m empty; git -C "$W" push -q origin main 2>/dev/null; tag v1.0.1
go v1.0.1 --push; is "the same content: success" "$RC" 0
has "the same content: said" "$OUT" "nothing to publish"
is "the same content: nothing pushed" "$(state)" "$BEFORE"

# a file leaves the kit, a new top folder comes
git -C "$W" rm -q kit/old; mkdir "$W/secretplans"; echo x > "$W/secretplans/x"; echo two > "$W/kit/file"; commit two; tag v1.1.0
go v1.1.0 --push; is "the second release: success" "$RC" 0
has "the versions" "$OUT" "v1.0.0 -> v1.1.0"
is "a file that left the kit is taken out" "$(pub ls-tree -r --name-only main | grep -c '^kit/old$')" 0
is "a new top folder is not published" "$(pub ls-tree -r --name-only main | grep -c '^secretplans/')" 0
upd "$T/onmain"; is "the clone on main: the second release" "$(git -C "$T/onmain" describe --tags)" v1.1.0
upd "$T/ontag"; is "the clone on no branch: the second release" "$(git -C "$T/ontag" describe --tags)" v1.1.0

BEFORE=$(state)
go v1.0.1 --push; is "an older version: refused" "$RC" 5
has "an older version: both named" "$OUT" "v1.0.1 is not above the public one, v1.1.0"

# a tag of a branch that is not merged
git -C "$W" checkout -q -b side; echo side > "$W/kit/file"; git -C "$W" commit -q -am side
git -C "$W" tag v2.0.0; git -C "$W" push -q origin side v2.0.0 2>/dev/null; git -C "$W" checkout -q main
go v2.0.0 --push; is "a tag not on main: refused" "$RC" 3
has "a tag not on main: named" "$OUT" "v2.0.0 is not on the private origin/main"

# a private value: the address is put together here, so that this file holds none
echo "the host is 172.$((16+3)).$((40+2)).77" > "$W/docs/host.tmp"; commit private; tag v1.2.0
go v1.2.0 --push; is "a private value in the export: refused" "$RC" 6
has "a private value in a file .gitignore names: the file named" "$OUT" "docs/host.tmp"
git -C "$W" rm -q -f docs/host.tmp; commit mended

# a test that fails in the release: it needs a file that is not published
printf 'import os, unittest\nclass T(unittest.TestCase):\n    def test_b(self):\n        self.assertTrue(os.path.exists("openspec/plan.md"))\n' > "$W/tests/test_b.py"
commit needs-private; tag v1.3.0
( cd "$W" && python3 -m unittest discover -s tests >/dev/null 2>&1 ); is "the test passes in the working copy" "$?" 0
go v1.3.0 --push; is "a test fails in the release: refused" "$RC" 7
has "the test named" "$OUT" "test_b"
git -C "$W" rm -q tests/test_b.py; printf '#!/bin/sh\nexit 1\n' > "$W/tests/a.test.sh"; commit bad-script; tag v1.3.1
go v1.3.1 --push; is "a script fails in the release: refused" "$RC" 7
has "the script named" "$OUT" "tests/a.test.sh"
printf '#!/bin/sh\nexit 0\n' > "$W/tests/a.test.sh"; commit good-script
is "none of the refusals pushed" "$(state)" "$BEFORE"

# a push that is refused: the public repository takes no push
echo three > "$W/kit/file"; commit three; tag v1.4.0
# only the tag is refused: the commit must not get in alone
mkdir -p "$PUBR/hooks"; printf '#!/bin/sh\ncase $1 in refs/tags/*) exit 1 ;; esac\n' > "$PUBR/hooks/update"; chmod +x "$PUBR/hooks/update"
go v1.4.0 --push; is "a refused push: failure" "$RC" 8
is "a refused push: neither the commit nor the tag" "$(state)" "$BEFORE"
rm "$PUBR/hooks/update"
is "no push by force in the command" "$(grep -c -E 'push.*(--force|-f |\+refs|--mirror)' "$REPO/.github/publish-public.sh")" 0

# the tools are not those of main: a scanner edited in the working copy guards nothing
echo "# edited" >> "$W/.github/privacy-allow.txt"
go v1.4.0 --push; is "edited tools: refused" "$RC" 2
has "edited tools: said" "$OUT" "not those of the private origin/main"
git -C "$W" checkout -q -- .github
echo x > "$W/.github/extra"; go v1.4.0 --push; is "a new file among the tools: refused" "$RC" 2; rm "$W/.github/extra"
# a local tag that points elsewhere is not what is published
git -C "$W" tag -f v1.1.0 HEAD >/dev/null 2>&1
go v1.1.0 --push; is "a local tag moved: the origin's tag is read, and it is not above" "$RC" 5
git -C "$W" tag -d v1.1.0 >/dev/null

# somebody pushed to the public main
git -C "$T/seed" pull -q origin main 2>/dev/null; echo foreign > "$T/seed/foreign"; git -C "$T/seed" add -A
git -C "$T/seed" commit -q -m "a foreign commit"; git -C "$T/seed" push -q origin main 2>/dev/null
BEFORE=$(state)
go v1.4.0 --push; is "a foreign commit on the public main: refused" "$RC" 4
has "the commit named" "$OUT" "a foreign commit"
is "nothing pushed over it" "$(state)" "$BEFORE"

echo "publish-public.test.sh: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
