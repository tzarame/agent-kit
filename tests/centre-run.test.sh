#!/usr/bin/env bash
# tests/centre-run.test.sh - how the control centre is started (the change centre-run): --bind tailscale with a
# stand-in tailscale on PATH (an address, none, one that comes late with --wait), and a port that is taken, for the
# centre and for the dashboard. HOME is a temp folder; no tmux. Exit 0 when every case passes.
REPO=$(cd "$(dirname "$0")/.." && pwd -P)
T=$(mktemp -d) || exit 1; T=$(cd "$T" && pwd -P)
PIDS=""
cleanup() { for p in $PIDS; do kill "$p" 2>/dev/null; done; rm -rf "${T:?}"; }
trap cleanup EXIT
export HOME="$T/home"; mkdir -p "$HOME" "$T/ts" || exit 1
freeport() { python3 -I -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
PASS=0; FAIL=0; OUT=""; N=0
check() { if [ "$2" = 0 ]; then PASS=$((PASS+1)); echo "ok   - $1"; else FAIL=$((FAIL+1)); echo "FAIL - $1"; fi; }
# up PROGRAM WORDS...: the program started, its lines in a file of this start alone, until it says where it is (10
# seconds at most); OUT has its lines, PID its process, which stays up
up() {
  N=$((N+1)); local f="$T/out.$N" prog=$1; shift
  PATH="$T/ts:$PATH" python3 -I "$REPO/$prog" "$@" > "$f" 2>&1 &
  PID=$!; PIDS="$PIDS $PID"
  for _ in $(seq 100); do grep -q ' on http://' "$f" && break; kill -0 "$PID" 2>/dev/null || break; sleep 0.1; done
  OUT=$(cat "$f")
}
ts() { printf '#!/bin/sh\n%s\n' "$1" > "$T/ts/tailscale"; chmod +x "$T/ts/tailscale"; }
LO2="127.0.0.$((1 + 1))"   # a second loopback address, in place of a Tailscale one

P=$(freeport); ts "echo $LO2"
up centre/centre.py --port "$P" --bind tailscale; kill "$PID" 2>/dev/null
printf '%s' "$OUT" | grep -q "^centre on http://$LO2:$P/" && ! printf '%s' "$OUT" | grep -q 'no Tailscale address'
check "bind tailscale: the centre on the address tailscale gives" $?

P=$(freeport); ts "exit 1"
up centre/centre.py --port "$P" --bind tailscale; kill "$PID" 2>/dev/null
printf '%s' "$OUT" | grep -q '^no Tailscale address: the centre is on this machine only' \
  && printf '%s' "$OUT" | grep -q "^centre on http://127.0.0.1:$P/"
check "bind tailscale: 127.0.0.1 and a word when tailscale gives no address" $?

P=$(freeport); ts "[ -f '$T/asked' ] && echo $LO2 && exit 0; : > '$T/asked'; exit 1"
up centre/centre.py --port "$P" --bind tailscale --wait 6; kill "$PID" 2>/dev/null
printf '%s' "$OUT" | grep -q "^centre on http://$LO2:$P/"
check "bind tailscale with --wait: the address that comes at the second asking" $?

P=$(freeport); ts "echo $LO2"
up centre/centre.py --port "$P" --bind 127.0.0.1; first=$PID
up centre/centre.py --port "$P" --bind 127.0.0.1; wait "$PID"; rc=$?
[ "$rc" = 1 ] && [ "$(printf '%s\n' "$OUT" | wc -l)" = 1 ] && ! printf '%s' "$OUT" | grep -q Traceback \
  && printf '%s' "$OUT" | grep -q "^the port $P on 127.0.0.1 is taken: the centre may be running already"
check "a taken port: the centre says it in one line, exit 1" $?
kill "$first" 2>/dev/null

P=$(freeport)
up dashboard/dash.py --port "$P"; first=$PID
up dashboard/dash.py --port "$P"; wait "$PID"; rc=$?
[ "$rc" = 1 ] && [ "$(printf '%s\n' "$OUT" | wc -l)" = 1 ] && ! printf '%s' "$OUT" | grep -q Traceback \
  && printf '%s' "$OUT" | grep -q "^the port $P on 127.0.0.1 is taken: the dashboard may be running already"
check "a taken port: the dashboard says it in one line, exit 1" $?
kill "$first" 2>/dev/null

echo "passed $PASS, failed $FAIL"; [ "$FAIL" = 0 ]
