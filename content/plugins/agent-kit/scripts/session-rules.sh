#!/usr/bin/env bash
# session-rules.sh - a SessionStart hook: gives the session the common rules (system-prompt.md), its own (agent.md)
# and its role's text. It runs at each start, resume and compaction, so the rules are there after a compaction too.
# A session the kit started has AGENT_KIT_PROMPT: 1, its agent's system prompt; 0, Claude Code's own with nothing of
# the kit's. Either way the hook gives nothing.
[ -n "${AGENT_KIT_PROMPT:-}" ] && exit 0
d=$(dirname "$(readlink -f "$0")")/..
# a session started as an agent of the build's list (built-agents.json: a JSON array of PLUGIN:NAME) has the rules
# in that agent's prompt: Claude Code names the agent in the hook's input (agent_type). An input or a list that
# cannot be read, or no python3, gives the rules: twice at the worst, never none
python3 -I -c '
import json, re, sys
try:
    agent = json.load(sys.stdin).get("agent_type")
    with open(sys.argv[1], encoding="utf-8") as f:
        listed = json.load(f)
except Exception:
    sys.exit(1)
form = re.compile(r"[A-Za-z0-9_-]+:[A-Za-z0-9_-]+")
ok = isinstance(listed, list) and all(isinstance(a, str) and form.fullmatch(a) for a in listed)
sys.exit(0 if ok and isinstance(agent, str) and agent in listed else 1)
' "$d/built-agents.json" 2>/dev/null && exit 0
cat "$d/system-prompt.md" "$d/agent.md"
# the role: the agent's file (AGENT_KIT_ROLE) without its header
if [ -r "${AGENT_KIT_ROLE:-}" ]; then
  awk 'NR == 1 && $0 == "---" { h = 1; next } h && $0 == "---" { h = 0; next } !h' "$AGENT_KIT_ROLE"
fi
