#!/usr/bin/env bash
# tests/setup-root.test.sh - a program only root can install stops the preparing and the start (install-modes 2.3):
# tmux missing, no sudo, no apt-get, no terminal. HOME is a temp folder; PATH has the system's programs but tmux,
# sudo and the package managers. Exit 0 when every case passes.
REPO=$(cd "$(dirname "$0")/.." && pwd -P)
T=$(mktemp -d) || exit 1
T=$(cd "$T" && pwd -P)
trap 'rm -rf "$T"' EXIT
BIN="$T/bin"
mkdir -p "$BIN" "$T/home/site" || exit 1
for f in /usr/bin/* /bin/*; do
  b=${f##*/}
  case $b in tmux|sudo|apt|apt-get|dpkg|pacman|dnf|claude|gh) continue ;; esac
  [ -e "$BIN/$b" ] || ln -s "$f" "$BIN/$b"
done
for p in git python3; do [ -e "$BIN/$p" ] || ln -s "$(command -v "$p")" "$BIN/$p"; done
PASS=0 FAIL=0
ok() { PASS=$((PASS+1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL+1)); echo "FAIL $1"; }
run() { env -i HOME="$T/home" PATH="$BIN" LANG=C.UTF-8 timeout 120 "$@" </dev/null >"$T/out" 2>&1; }

run bash "$REPO/install/setup.sh" --prepare; rc=$?
[ "$rc" = 1 ] && ok "the preparing exits 1" || bad "the preparing exits $rc, not 1"
grep -q "missing:.*tmux.*Install them as root.*apt-get install.*tmux" "$T/out" && ok "tmux is named with the root command" \
  || bad "no root command for tmux: $(tail -3 "$T/out")"

run "$REPO/bin/kit" start site; rc=$?
[ "$rc" = 1 ] && ok "the start exits 1" || bad "the start exits $rc, not 1"
grep -q "no session started" "$T/out" && ok "the start says no session started" || bad "no word of the stop: $(tail -3 "$T/out")"
grep -q "Install them as root" "$T/out" && ok "the start passes the root command on" || bad "the start hides the root command"
[ -z "$(ls "$T/home/.config/agent-kit/sessions" 2>/dev/null)" ] && ok "no session file" || bad "a session file was written"
[ ! -e "$T/home/.local/bin/kit" ] && ! grep -qs agent-kit "$T/home/.bashrc" && ok "nothing of installation written" \
  || bad "the preparing wrote the command or the shell line"

echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
