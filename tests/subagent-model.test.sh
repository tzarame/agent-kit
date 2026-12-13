#!/usr/bin/env bash
# tests/subagent-model.test.sh - tests of content/plugins/agent-kit/scripts/subagent-model.sh (PreToolUse on Agent: a
# call that names a model other than sonnet or haiku is denied). Exit 0 when every case passes.
REPO=$(cd "$(dirname "$0")/.." && pwd -P)
HOOK="$REPO/content/plugins/agent-kit/scripts/subagent-model.sh"
PASS=0 FAIL=0
ok() { PASS=$((PASS+1)); echo "ok   $1"; }
no() { FAIL=$((FAIL+1)); echo "FAIL $1"; [ -n "${2:-}" ] && printf '     %s\n' "$2"; }
# call JSON: the hook on this input; RC and OUT after it
call() { OUT=$(printf '%s' "$1" | bash "$HOOK" 2>&1); RC=$?; }
# agent MODEL: an Agent call with this model ("-" for a call with no model)
agent() { call "$(python3 -c 'import json,sys; t={"subagent_type":"Explore","prompt":"x"}
if sys.argv[1]!="-": t["model"]=json.loads(sys.argv[1])
print(json.dumps({"hook_event_name":"PreToolUse","tool_name":"Agent","tool_input":t}))' "$1")"; }
denied() { [ "$RC" = 0 ] && [[ $OUT == *'"permissionDecision": "deny"'* ]]; }
passed() { [ "$RC" = 0 ] && [ -z "$OUT" ]; }

# 1. no model, haiku, sonnet, their full names: pass
r=1; for m in - '"haiku"' '"sonnet"' '"Sonnet"' '"claude-haiku-4-5"' '"claude-sonnet-4-6"' '"claude-haiku-4-5-20251001"' '"sonnet[1m]"' '""' 'null'; do
  agent "$m"; passed || { r=0; no "1 passes: $m" "rc=$RC $OUT"; }
done; [ "$r" = 1 ] && ok "1 no model, haiku and sonnet pass"

# 2. any other model: denied, with the reason
r=1; for m in '"opus"' '"fable"' '"inherit"' '"claude-opus-4-8"' '"opusplan"' '"best"' '"not-sonnet"' '"sonnet opus"' '"gpt-5"' '7' '["haiku"]'; do
  agent "$m"; denied || { r=0; no "2 denied: $m" "rc=$RC $OUT"; }
done; [ "$r" = 1 ] && ok "2 another model is denied"
agent '"opus"'; if [[ $OUT == *"haiku or sonnet"* ]] && python3 -c 'import json,sys; json.loads(sys.argv[1])' "$OUT"; then ok "3 the denial is JSON with the reason"; else no "3 reason" "$OUT"; fi

# 4. input it cannot read: passes, exit 0
r=1; for j in '' 'not json' '[]' '{}' '{"tool_input":null}' '{"tool_input":"x"}'; do
  call "$j"; passed || { r=0; no "4 unreadable: $j" "rc=$RC $OUT"; }
done; [ "$r" = 1 ] && ok "4 unreadable input passes"

# 5. the plugin calls it on Agent
if python3 -c 'import json,sys
g=[h for h in json.load(open(sys.argv[1]))["hooks"]["PreToolUse"] if h.get("matcher")=="Agent"]
sys.exit(0 if len(g)==1 and "subagent-model.sh" in g[0]["hooks"][0]["command"] else 1)' "$REPO/content/plugins/agent-kit/hooks/hooks.json"; then ok "5 the hook is in hooks.json on Agent"; else no "5 hooks.json"; fi

echo "$PASS passed, $FAIL failed"; [ "$FAIL" = 0 ]
