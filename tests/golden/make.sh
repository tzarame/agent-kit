#!/usr/bin/env bash
# tests/golden/make.sh - records what the Python kit prints for `kit start --dry-run` and the exit code, for the
# fixed inputs of tests/golden/dry-run/. For each folder NAME there, a temp HOME is made from NAME/home/ with fake
# programs on the PATH, `kit` is run with the words of NAME/args (one per line), and tests/golden/dry-run/NAME.out
# is written. See tests/golden/README.md. Run: bash tests/golden/make.sh
set -u
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)
GOLDEN=$REPO/tests/golden/dry-run
PY=$(command -v python3) || { echo "make.sh: no python3" >&2; exit 1; }

TMP=$(mktemp -d) || exit 1
TMP=$(cd "$TMP" && pwd -P)
trap 'rm -rf "$TMP"' EXIT

# fake programs: the ones the kit looks for on the PATH, which do nothing
FAKE=$TMP/fake
mkdir -p "$FAKE"
for p in git tmux curl gh; do printf '#!/bin/sh\nexit 0\n' > "$FAKE/$p"; done
printf '#!/bin/sh\necho "2.1.337 (Claude Code)"\n' > "$FAKE/claude"
chmod +x "$FAKE"/*

# the kit's command with the one thing that is random, a session's ID, fixed at zzzz
cat > "$TMP/run.py" <<PYEOF
import sys
sys.path.insert(0, "$REPO")
from kit import cli, io
io.Io.new_id = lambda self: "zzzz"
sys.exit(cli.main(sys.argv[1:]))
PYEOF

# the marks: a path of the temp HOME, of the kit's folder, of Python, the fixed ID and a time
mark() {
  sed -e "s#$1#<HOME>#g" -e "s#$REPO#<KIT>#g" -e "s#$PY#<PYTHON>#g" -e 's#zzzz#<ID>#g' \
      -E -e 's#[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([+-][0-9]{2}:[0-9]{2}|Z)#<TIME>#g'
}

status=0
for dir in "$GOLDEN"/*/; do
  name=$(basename "$dir")
  [ -f "$dir/args" ] || continue
  home=$TMP/home-$name
  rm -rf "$home"; mkdir -p "$home"
  [ -d "$dir/home" ] && cp -a "$dir/home/." "$home/"
  printf '{"hasCompletedOnboarding": true}\n' > "$home/.claude.json"
  mapfile -t words < "$dir/args"
  (cd "$home" && env -i HOME="$home" PATH="$FAKE:/usr/bin:/bin" TMUX_TMPDIR="$home" \
      "$PY" -I "$TMP/run.py" "${words[@]}" > "$TMP/stdout" 2> "$TMP/stderr")
  rc=$?
  {
    echo "== stdout =="
    mark "$home" < "$TMP/stdout"
    echo "== stderr =="
    mark "$home" < "$TMP/stderr"
    echo "exit: $rc"
  } > "$GOLDEN/$name.out" || status=1
done
exit $status
