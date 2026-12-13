#!/usr/bin/env bash
# subagent-model.sh - a PreToolUse hook on Agent: a call that names a model other than sonnet or haiku is denied, so
# a subagent never runs on a larger model than those two. A call with no model passes: the agent's definition or
# CLAUDE_CODE_SUBAGENT_MODEL (the kit's subagent_model) sets it. Input it cannot read passes untouched.
IN=$(cat) || exit 0
AGENT_IN="$IN" python3 - <<'PY' || exit 0
import json, os, re, sys
try:
    model = json.loads(os.environ["AGENT_IN"])["tool_input"].get("model")
except (ValueError, KeyError, TypeError, AttributeError):
    sys.exit(0)
if model is None or model == "":
    sys.exit(0)
if isinstance(model, str) and re.fullmatch(r"(claude-)?(sonnet|haiku)(-[a-z0-9.-]+)?(\[[0-9a-z]+\])?", model.strip().lower()):
    sys.exit(0)
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
    "permissionDecisionReason": "A subagent runs on haiku or sonnet only: call it again with model haiku or sonnet, or with no model."}}))
PY
exit 0
