#!/usr/bin/env bash
# task-stop.sh - a Stop hook: in a session started for a task (kit task give sets AGENT_KIT_TASK), gives the turn's
# end to kit task stop, which writes the session's answer into the task. An answer that does not end the task is sent
# back: kit task stop prints Claude Code's words for it ({"decision": "block", "reason": ...}), and the session goes
# on. The hook itself never fails the turn.
[ -n "${AGENT_KIT_TASK:-}" ] || exit 0
KIT="$(dirname "$0")/../../../../bin/kit"
[ -x "$KIT" ] || exit 0
timeout 10 "$KIT" task stop 2>/dev/null
exit 0
