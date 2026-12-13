#!/usr/bin/env bash
# install/update.sh [--no-restart] - kit update: the kit's copy moved on (install/common.sh repo_update: the branch
# main followed, else the latest release); then, by the new copy's own update.sh (kit-update, decision 6), its
# set-up by the mode (decision 1): installed (the command ~/.local/bin/kit is this copy's) setup.sh --no-start,
# else setup.sh --prepare; then each running session of the kit started anew when it is idle (kit restart --all,
# decision 5), unless --no-restart. It asks nothing, so the centre can call it over ssh as a person calls it at the
# machine. The last line says what happened, and the exit code is 0 when the copy is at the newest (moved now, or
# there already), 1 when it is not, 2 for a wrong key, and 3 when it moved but the set-up left work not done (a
# sign-in missing, a package not installed) or the command kit is of another copy, which this run did not change:
# the new kit is there, the machine needs a look.
set -uo pipefail
RESTART=1
for a in "$@"; do
  case "$a" in --no-restart) RESTART=0 ;; *) echo "kit update: unknown key $a (kit update [--no-restart])"; exit 2 ;; esac
done
[ "$(id -u)" != 0 ] || { echo "kit update: not updated: run this as the agent's user, not as root"; exit 1; }
HERE=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd -P); KIT=$(cd "$HERE/.." && pwd -P)
# shellcheck source=install/common.sh
source "$HERE/common.sh"
export PATH="$HOME/.local/bin:$PATH"
command -v git >/dev/null || { echo "kit update: not updated: git is not installed"; exit 1; }
at() { git -C "$KIT" describe --tags --always 2>/dev/null || echo "?"; }
if [ -z "${AGENT_KIT_UPDATE_FROM:-}" ]; then
  WAS=$(at)
  REPO_ROOT=$KIT; AGENT_KIT_YES=1 repo_update
  if [ "$REPO_UPDATED" = 0 ]; then
    if [ -n "$REPO_WHY" ]; then echo "kit update: not updated: $REPO_WHY; at $WAS"; exit 1; fi
    echo "kit update: nothing new; at $WAS"; exit 0
  fi
  python3 -I "$KIT/kit/__main__.py" setup-log "the kit's copy $KIT moved from $WAS to $(at)" 2>/dev/null || true
  # the steps after the move are the new copy's: its own update.sh, read from its start. git put a new file in this
  # one's place, it did not write into it, so this run read the old one to here. A copy whose update.sh does not
  # take the run on (one before this word, or none) would move nothing and set nothing up: this one goes on
  if grep -qF 'AGENT_KIT_UPDATE_FROM:-' "$KIT/install/update.sh" 2>/dev/null; then
    AGENT_KIT_UPDATE_FROM=$WAS exec bash "$KIT/install/update.sh" "$@"
  fi
  AGENT_KIT_UPDATE_FROM=$WAS
fi
WAS=$AGENT_KIT_UPDATE_FROM; unset AGENT_KIT_UPDATE_FROM
# the mode: installed when the command kit is this copy's: the set-up's link, or the file a set-up before bin/kit
# wrote, which ran this copy's kit/__main__.py (the set-up with --no-start turns it into the link)
CMD="$HOME/.local/bin/kit"
installed() {
  [ "$(readlink -f "$CMD" 2>/dev/null)" = "$KIT/bin/kit" ] && return 0
  [ -f "$CMD" ] && [ ! -L "$CMD" ] || return 1
  local p
  p=$(sed -n 's/^exec python3 -I \(.*\) "\$@"$/\1/p' "$CMD" | head -n 1); p=${p#\'}; p=${p%\'}
  [ -n "$p" ] && [ "$(readlink -f "$p" 2>/dev/null)" = "$KIT/kit/__main__.py" ]
}
if installed; then SET=(--no-start); else SET=(--prepare); fi
# a command kit of another copy (not none: that is a start without installation) is said, and left as it is
OTHER=
if [ "${SET[0]}" = --prepare ] && { [ -e "$CMD" ] || [ -L "$CMD" ]; }; then
  OTHER=$(sed -n 's/^exec python3 -I \(.*\) "\$@"$/\1/p' "$CMD" 2>/dev/null | head -n 1); OTHER=${OTHER#\'}; OTHER=${OTHER%\'}
  [ ! -L "$CMD" ] || OTHER=$(readlink -f "$CMD" 2>/dev/null || readlink "$CMD")   # a link to nothing too
  [ -n "$OTHER" ] || OTHER=$CMD
fi
# the set-up asks nothing and waits for no person (AGENT_KIT_NO_ASK), in a session of its own with no input
S=(); ! command -v setsid >/dev/null || S=(setsid -w)
# the control centre's unit is started anew by the set-up (the change centre-run), unless --no-restart
NR=(); [ "$RESTART" = 1 ] || NR=(AGENT_KIT_NO_RESTART=1)
env AGENT_KIT_UPDATED=1 AGENT_KIT_NO_ASK=1 "${NR[@]+"${NR[@]}"}" "${S[@]+"${S[@]}"}" bash "$KIT/install/setup.sh" "${SET[@]}" < /dev/null; RC=$?
if [ "$RC" != 0 ]; then
  echo "kit update: the running sessions keep the old code: the set-up is to be mended first; then kit restart --all"
  echo "kit update: moved from $WAS to $(at), but the set-up left work not done (exit $RC)"; exit 3; fi
if [ "$RESTART" = 1 ]; then
  python3 -I -u "$KIT/kit/__main__.py" restart --all < /dev/null   # -u: each line at once, also into a file
else
  echo "kit update: the running sessions keep the old code (--no-restart): kit restart --all"
fi
if [ -n "$OTHER" ]; then
  echo "kit update: the command $CMD is of another copy ($OTHER) and was left so: bash $KIT/install/setup.sh makes it this copy's"
  echo "kit update: moved from $WAS to $(at), but the command kit is of another copy"; exit 3
fi
echo "kit update: moved from $WAS to $(at)"; exit 0
