#!/usr/bin/env bash
# session-conversation.sh - a SessionStart hook (startup, resume, clear, compact): in a session of the kit
# (AGENT_KIT_SESSION, an ID whose config ~/.config/agent-kit/sessions/ID.json is there), the conversation it is in
# now, the session_id of the hook's input, written to sessions/ID.conversation: a new file moved into place, so the
# last one written is the session's. kit kill and kit list keep it, for kit restart ID after the session ended (the
# change past-sessions). It prints nothing and always exits 0: a session never waits on it or fails by it.
exec 2>/dev/null
sid=${AGENT_KIT_SESSION:-}
[[ $sid =~ ^[a-z0-9]{4}$ ]] || exit 0
dir="${HOME:-/nonexistent}/.config/agent-kit/sessions"
[ -f "$dir/$sid.json" ] || exit 0
IN=$(head -c 1048576) || exit 0
cid=$(HOOK_IN="$IN" python3 -I -c '
import json, os, re
try:
    d = json.loads(os.environ["HOOK_IN"])
except ValueError:
    raise SystemExit(0)
c = d.get("session_id") if isinstance(d, dict) else None
if isinstance(c, str) and re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", c):
    print(c)
') || exit 0
[ -n "$cid" ] || exit 0
tmp=$(mktemp "$dir/.$sid.conversation.XXXXXX") || exit 0
if printf '%s\n' "$cid" > "$tmp" && mv -f "$tmp" "$dir/$sid.conversation"; then
    exit 0
fi
rm -f "$tmp"
exit 0
