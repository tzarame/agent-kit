#!/usr/bin/env bash
# tests/centre-page.test.sh - the control centre's page (centre/page.html): served with its policy, the parts and states
# it names are in it, the rules of the page hold in its source (no innerHTML, no eval, no document.write, no outside
# address in src or href), its script parses, the address builder and the state word work on a fake document (when node
# is on PATH). The centre runs on a free port of 127.0.0.1 with HOME a temp folder and a fake tailscale on PATH.
# Exit 0 when every case passes.
REPO=$(cd "$(dirname "$0")/.." && pwd -P)
PAGE="$REPO/centre/page.html"
# node: on PATH, else the one the editor's server keeps in the real home (HOME is replaced below)
REAL_HOME=$(getent passwd "$(id -un)" | cut -d: -f6)
command -v node >/dev/null 2>&1 || for d in "$REAL_HOME"/.vscode-server/cli/servers/Stable-*/server; do
  [ -x "$d/node" ] && { PATH="$d:$PATH"; break; }
done
T=$(mktemp -d) || exit 1; T=$(cd "$T" && pwd -P)
cleanup() { [ -n "$SRV" ] && kill "$SRV" 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
export HOME="$T/home"; BIN="$T/bin"; mkdir -p "$HOME" "$BIN" || exit 1
printf '#!/bin/sh\nexit 1\n' > "$BIN/tailscale"; chmod +x "$BIN/tailscale"
export SHELL=/bin/sh
PORT=$(python3 -I -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
B="http://127.0.0.1:$PORT"
PASS=0; FAIL=0; SRV=""
check() { if [ "$2" = 0 ]; then PASS=$((PASS+1)); echo "ok   - $1"; else FAIL=$((FAIL+1)); echo "FAIL - $1"; fi; }
# the text of the script of the page, for the source rules
script() { python3 -I -c 'import sys,re; s=open(sys.argv[1],encoding="utf-8").read(); m=re.search(r"<script>(.*?)</script>", s, re.S); sys.stdout.write(m.group(1))' "$PAGE"; }

# 1. the page served at / with its policy, and the parts and states it names
python3 -I "$REPO/centre/centre.py" --port "$PORT" > "$T/server.log" 2>&1 &
SRV=$!
for _ in $(seq 50); do curl -s -o /dev/null "$B/api/v1/hello" && break; sleep 0.1; done
hdr=$(curl -s -D - -o "$T/page" "$B/")
code=$(printf '%s' "$hdr" | head -1 | tr -d '\r')
printf '%s' "$code" | grep -q ' 200' && printf '%s' "$hdr" | grep -qi "^content-security-policy: .*default-src 'self'" \
  && grep -q '<title>Control centre' "$T/page"
check "page: 200 with the policy header and the title" $?
for w in "By machine" "By group" "Found on the network" "Add a machine" "Create group" "Another centre is running on" \
  "not in this version" "does not answer" "key refused" "older version" "Turn off" "Turn on" "Remove" "Machine tools of " \
  "Terminal" "Telemetry" "Costs" "estimate at API prices" "Update all" "are outdated" "update to " "up to date" "restart to apply" "Update" "Notes" "Console" "Files" "New agent" "tmux sessions" "Delete group" "Take out" "Add to group" \
  "Data arrives" "Check" "Last record" "Logs in Grafana" "Traces in Langfuse" "Links of the agents" "Save links" \
  "Repository for the settings (owner/name)" "Save to the repository" "Load from the repository" \
  "Add over SSH" "asked once, not kept" "Install and add" "Copy" "Owner's public key" "Install command" \
  "Hosts" "Add a host" "Agents run on it" "It makes machines" "Incus address, inside Tailscale" "Incus project" \
  "Make a machine" "Cloud-init of the profile" "Refresh" \
  "Projects of all hosts" "what runs and what waits, on every host" "Show on its host" "Not in this list" \
  "The kit has no word that takes a drop back" "is given to no agent; its file is kept there" "a new session works it" "The file is too long for the page: this is its end"; do
  grep -qF "$w" "$T/page"; check "page: names $w" $?
done
cmp -s "$T/page" "$PAGE"; check "page: served as the file on disk" $?
grep -q 'Label (task label for the costs, for example 267)' "$T/page" && grep -q 'name="label"' "$T/page"
check "page: a Label field with its hint, in the agent's form" $?
grep -q 'value="code-server"' "$T/page" && grep -q 'value="vscode"' "$T/page" && grep -q 'value="tmux"' "$T/page"
check "page: the launch select offers tmux, code-server and vscode" $?

# 2. the source rules
S="$T/script.js"; script > "$S"
! grep -Eq 'innerHTML|outerHTML|insertAdjacentHTML' "$S"; check "source: no innerHTML" $?
! grep -Eq '(^|[^A-Za-z_])eval\(' "$S"; check "source: no eval(" $?
! grep -q 'document\.write' "$S"; check "source: no document.write" $?
! grep -Eq '(src|href)[[:space:]]*=[[:space:]]*["'\'']?https?://' "$PAGE"; check "source: no outside address in src or href" $?
! grep -Eq 'setAttribute\([^)]*(src|href)[^)]*https?://' "$S"; check "source: no outside address set by setAttribute" $?
grep -q 'function api(machine, path)' "$S" && grep -q '"/machines/" + encodeURIComponent(machine) + API + path' "$S"
check "source: one address builder for the machines' dashboards" $?
grep -q 'sessionStorage' "$S"; [ $? = 1 ]; check "source: no key kept in the browser" $?
grep -q 'data-kind' "$PAGE" && grep -q 'aria-expanded' "$S"; check "source: tool buttons say whether their panel is open" $?
grep -q 'function agentsPart' "$PAGE" && grep -q '"/agents"' "$PAGE" && grep -q 'Start an agent' "$PAGE" \
  && grep -q 'Its conversation stays on the machine' "$PAGE" && grep -q 'knownAgents = got.agents' "$PAGE" \
  && grep -q 'chats\[k\] ? chatPart(k) : null' "$PAGE" && grep -q 'on: () => restartAgent(host, machine, x) }, \["Restart"\]' "$PAGE" \
  && grep -q 'a.ended = got.ended || \[\]' "$PAGE" && grep -q 'on: () => bringBack(host, machine, x) }, \["Bring back"\]' "$PAGE" \
  && grep -q '"Ended on " + where + ", the newest first"' "$PAGE"
check "hosts: the agents of a host and of a machine are listed, started from a form, stopped and restarted after a question, each with its chat; the ended ones listed apart, each brought back after a question" $?
grep -q 'function tasksPart' "$PAGE" && grep -q '"/tasks"' "$PAGE" && grep -q '\.\.\.tasksPart(host, machine)\]' "$PAGE" \
  && grep -q 'taskDo(host, machine, "/answer", { project: p.project, id: x.id, text: said.value }' "$PAGE" \
  && grep -q 'taskDo(host, machine, "/run", { project: p.project, agent: agent.value }' "$PAGE" \
  && grep -q 'taskDo(host, machine, "", { project: project.value.trim(), goal: goal.value }' "$PAGE" \
  && grep -q 'taskDo(host, machine, "/give", { project: p.project, id: x.id, agent: who }' "$PAGE" \
  && grep -q 'taskDo(host, machine, "/drop", { project: p.project, id: x.id }' "$PAGE" \
  && grep -q '\[agentsPath, tasksPath\].map' "$PAGE"
check "hosts: the tasks of a host and of a machine are read with its agents; one is added, one answered, the open ones given, one given, one dropped, through the centre's routes" $?
# the look of design/DESIGN.md: the menu at the left with the pages, pastel accents, no glow and no marked corners
grep -q '<nav id="menu"' "$PAGE" && grep -q 'data-go="hosts"' "$PAGE" && grep -q 'data-go="settings"' "$PAGE" \
  && grep -q -- '--cy:#8FD3E8' "$PAGE" && grep -q 'id="host-add-open" class="add"' "$PAGE"
check "look: the menu with its pages, the pastel accents, the filled Add host" $?
# Projects is the menu's first item and the page a panel opens on (design, decision 1)
[ "$(grep -o 'data-go="[a-z]*"' "$PAGE" | head -1)" = 'data-go="projects"' ] && grep -q 'PAGES.hasOwnProperty(asked) ? asked : "projects"' "$PAGE"
check "projects: the menu's first item, and the page a panel opens on" $?
! grep -qi '22E3FF\|FF4FD8\|@keyframes\|section::before\|drop-shadow\|0 0 1[0-9]px' "$PAGE"
check "look: no neon colour, no glow, no marked corner, nothing that moves" $?
grep -q 'max-width: 560px' "$PAGE" && grep -A4 'max-width: 560px' "$PAGE" | grep -q 'form .grid'
check "layout: forms in one column on phones" $?
grep -q 'min-height:44px' "$PAGE"; check "layout: 44 px targets" $?
! grep -v 'minmax\|@media' "$PAGE" | grep -Eq 'min-width: *[0-9]{3,}px'
check "layout: no fixed width wider than 360 px" $?
grep -q 'overflow-x:hidden' "$PAGE"; check "layout: no page horizontal scroll" $?
grep -q 'button:focus-visible' "$PAGE"; check "layout: visible focus on buttons" $?
grep -q 'role="alert"' "$PAGE" && grep -q 'role="status"' "$PAGE"; check "page: alerts and status lines are announced" $?
grep -q 'data-fid' "$PAGE" && grep -q 'function keepFocus(fn)' "$S"; check "source: focus kept by a stable data-fid after a rebuild" $?
grep -q 'id="hosts-say" class="note" role="status"' "$PAGE" && grep -q '<form id="host-add"' "$PAGE" && grep -q 'id="host-add-error" class="note bad" role="alert"' "$PAGE"
check "hosts: the section with its status line announced, the form to add a host and its error" $?
! grep -q 'host.*innerHTML\|innerHTML.*host' "$S" && grep -q 'el("pre", { cls: "screen", tabindex: "0", "aria-label": "The centre.s certificate for this host" }, \[e.certificate\])' "$S"
check "hosts: the certificate, the key, the cloud-init and the lists are set as text only" $?
grep -q 'name="port"' "$PAGE" && grep -q 'name="jump"' "$PAGE" && grep -q 'body.port = v("port"); body.jump = v("jump")' "$S" \
  && grep -q '"data-sign": "claude"' "$S" && grep -q 'claude auth login' "$S" && ! grep -q 'incus_url' "$PAGE"
check "hosts: the form has a port and a jump host for ssh; a host's card says the sign-in of Claude and GitHub; no single Incus of the settings" $?

grep -q '<button id="agent-new-open" class="main"' "$PAGE" && grep -q '<form id="agent-new"' "$PAGE" && grep -q '<select name="place" required>' "$PAGE" \
  && grep -q 'function agentPlaces()' "$S" && grep -q 'text: "a new machine on " + h.name' "$S" && grep -q 'await startAgent(host, machine, project, agent)' "$S" \
  && grep -q 'id="agent-new-gone" class="note bad" role="status" hidden' "$PAGE" && grep -q 'For a new machine this opens its host.s own form' "$PAGE"
check "hosts: Create agent is one form that asks the project, the agent and where: a host with the kit, a running machine, or a new machine on an Incus; it says what it does for a new machine" $?

grep -q 'call(null, "GET", hostPath(name, "/incus/instances"))' "$S" && grep -q 'call(null, "POST", hostPath(host, "/kit"))' "$S" \
  && grep -q 'call(null, "DELETE", hostPath(name))' "$S" && ! grep -q 'call(null, "[A-Z]*", "/incus/' "$S"
check "hosts: the machines, the kit and the removal are asked of a host of the list, nothing of the older single Incus" $?
grep -q 'window.confirm("Stop the machine " + name + " on " + host + "?")' "$S" && grep -q 'window.confirm("Remove " + name + " from the list? Its machines' "$S" \
  && ! grep -qi 'delete the machine' "$S" && ! grep -q 'call(null, "DELETE", hostPath([a-z.]*, "/incus' "$S"
check "hosts: a stop and a removal from the list ask first; the page has no deletion of a machine" $?
grep -q 'if (!/took no file yet|not running|does not answer/i.test(last)) break;' "$S" && grep -q 'while (job.state === "running")' "$S"
check "hosts: a machine still starting is asked again for the kit; a host's install is read until its job ends" $?
grep -q 'overflow-wrap:anywhere' "$PAGE" && grep -q '\.mcard dl { grid-template-columns:minmax(0, 11rem) minmax(0, 1fr); }' "$PAGE"
check "layout: long disk path wraps, label column fixed" $?
grep -q 'form.row > .grow { flex:1 1 14rem; }' "$PAGE"; check "layout: a key form's label takes its own line on phones" $?
grep -q "target: \"_blank\", rel: \"noopener noreferrer\"" "$S" && [ "$(grep -c 'Logs in Grafana\|Traces in Langfuse' "$S")" = 2 ]
check "links: agent links open in a new tab with noopener noreferrer" $?
grep -q 'settings.grafana' "$S" && grep -q 'settings.langfuse' "$S" && grep -q 'isLink(settings.grafana)' "$S"
check "links: built from the centre's settings, only when a http or https address" $?
grep -q 'Load the settings from' "$S" && grep -q 'repo-load' "$S" && grep -q 'repo: f.elements.repo' "$PAGE"
check "repo: load asks with confirm() that it replaces the machines; buttons read from the saved repository" $?
grep -q 'function checkTelemetry' "$S" && grep -q '"/telemetry/check"' "$S" && grep -q '"/telemetry/arrives"' "$S"
check "telemetry: arrivals read and the check asked through the pass-through" $?
grep -Pzq 'runOn = false;\n  paintTop\(\);\n  await loadVersions\(\);' "$S"; check "source: versions read again when an update run ends" $?
grep -q 'does not answer/.test(v.error)' "$PAGE"; check "page: no 'does not answer' twice in one line" $?
grep -q '// pure:begin' "$PAGE" && grep -q '// pure:end' "$PAGE"; check "source: pure functions between their markers" $?
grep -q '// markdown:begin' "$PAGE" && grep -q '// markdown:end' "$PAGE"; check "source: Markdown renderer between its markers" $?

grep -q 'const PARKED = new Set(\["update", "agent-form", "ssh-add"\]);' "$S" \
  && [ "$(grep -c 'data-parked="' "$PAGE")" -ge 6 ] && grep -q 'if (parked("update")) return;' "$S" \
  && grep -q 'if (!parked("ssh-add")) call(null, "GET", "/ssh/key")' "$S"
check "parked: the update, the agent's form and the SSH add are not shown and nothing is asked for them" $?
grep -q 'f.elements.password.value = ""' "$S"; check "source: the SSH add clears the password field, whatever the answer" $?
grep -q 'navigator.clipboard.writeText' "$S"; check "source: the public key is copied with the clipboard" $?
grep -q '"/machines/ssh"' "$S" && grep -q '"/ssh/key"' "$S" && grep -q '"/machines/ssh/" + ' "$S"
check "source: the SSH add, its job and the public key read through the centre's own routes" $?
! grep -q 'localStorage' "$S"; check "source: nothing kept in localStorage" $?

# 3. script parses; the address builder and the state word on a fake document
grep -q 'id="survey-log"' "$PAGE" && grep -q 'list.filter((x) => x.ok)' "$PAGE" && ! grep -q 'no SSH sign-in' "$PAGE"
check "survey: the list holds only the machines that let the centre in; the others have the log" $?
grep -q 'prefillSsh(name, m.address, user)' "$PAGE" && grep -q '"survey-add:" + name' "$PAGE"
check "survey: a listed machine has an Add that fills the SSH form" $?
if command -v node >/dev/null 2>&1; then
  node --check "$S" 2>"$T/check.err"; check "script: node --check passes" $?
  cat > "$T/pure.js" <<'JS'
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("// pure:begin"), j = src.indexOf("// pure:end");
if (i < 0 || j < 0) throw new Error("pure markers");
const p = new Function(src.slice(i, j) + "; return { isOutdated, answered, costParts, sumCosts, sumLeaks, LEAK_RULES, outdatedSummary, isLink };")();
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
const near = (a, b) => Math.abs(a - b) < 1e-9;
ok("isLink: http and https with a host only", p.isLink("https://grafana.example.net") && p.isLink("http://10.0.0.5:3000/x") && !p.isLink("javascript:alert(1)") && !p.isLink("ftp://h") && !p.isLink("") && !p.isLink("https://") && !p.isLink("not a link"));
ok("outdated only when the dashboard says so", p.isOutdated({ outdated: true, installed: "1", latest: "2" }) && !p.isOutdated({ outdated: false }) && !p.isOutdated(null) && !p.isOutdated({ missing: true }));
ok("an answer with missing or unreachable is not an answer", p.answered({ outdated: false }) && !p.answered({ missing: true }) && !p.answered({ unreachable: "x" }) && !p.answered(undefined));
const d1 = { agents: [{ main: { usd: 1.5 }, subagents: { usd: 0.25 } }, { main: { usd: null }, subagents: { usd: 0.5 } }], total: { usd: 2.25 }, unpriced: ["x"] };
const cp = p.costParts(d1);
ok("costParts sums main and subagents, skipping nulls", near(cp.main, 1.5) && near(cp.subagents, 0.75) && cp.usd === 2.25);
ok("costParts keeps a null total as not priced", p.costParts({ agents: [], total: { usd: null } }).usd === null);
const rows = [
  { name: "a", parts: { main: 1, subagents: 2, usd: 3 } },
  { name: "b", parts: null },
  { name: "c", parts: { main: 4, subagents: 0, usd: null } },
  { name: "d", parts: { main: 0.5, subagents: 0.5, usd: 1 } },
];
const t = p.sumCosts(rows);
ok("sumCosts counts only machines with costs, of all added", t.counted === 3 && t.of === 4);
ok("sumCosts adds money and leaves unpriced out of the total", near(t.usd, 4) && near(t.main, 5.5) && near(t.subagents, 2.5));
ok("sumCosts names the unpriced machine", JSON.stringify(t.unpriced) === '["c"]');
const L = p.sumLeaks([
  { name: "a", leaks: { rules: { cache_miss: { count: 2, tokens: 100 }, big_result: { count: 1, tokens: 7 } } } },
  { name: "b", leaks: null },
  { name: "c", leaks: { rules: { cache_miss: { count: 3, tokens: 50 }, new_rule: { count: 9, tokens: 9 } } } },
  { name: "d", leaks: { error: "x" } },
]);
ok("sumLeaks counts by rule over the machines that answer, a rule not known as 0", L.counted === 2 && L.of === 4
  && L.count.cache_miss === 5 && L.count.big_result === 1 && L.count.tool_loop === 0 && L.tokens === 157
  && L.machines[1].name === "c" && L.machines[1].tokens === 50);
const pyRules = (fs.readFileSync(process.argv[3], "utf8").match(/^RULES = \((.*)\)$/m) || [, ""])[1].replace(/[" ]/g, "").split(",");
ok("the centre's page knows every rule of the analyst", JSON.stringify(p.LEAK_RULES.map((r) => r[0])) === JSON.stringify(pyRules));
ok("sumCosts with nothing counted has no money", p.sumCosts([{ name: "x", parts: null }]).counted === 0);
const allNull = p.sumCosts([{ name: "y", parts: { main: 1, subagents: 0, usd: null } }]);
const part = p.sumCosts([{ name: "p", parts: p.costParts({ agents: [], total: { usd: 2, usd_partial: true } }) }]);
ok("sumCosts counts a partial machine's money and names it", near(part.usd, 2) && JSON.stringify(part.unpriced) === '["p"]');
ok("sumCosts with every machine unpriced says no price", allNull.usd === null && allNull.counted === 1);
const o = p.outdatedSummary([{ name: "a", ver: { outdated: true } }, { name: "b", ver: { outdated: false } }, { name: "c", ver: null }]);
ok("outdatedSummary counts outdated of those that answered", o.n === 1 && o.m === 2 && o.unknown === 1);
if (fail.length) process.exit(1);
JS
  node "$T/pure.js" "$S" "$REPO/dashboard/analyst.py" > "$T/pure.out" 2>&1
  rc=$?
  cat "$T/pure.out"
  check "pure: cost sums and outdated decision in node" $rc
  cat > "$T/helpers.js" <<'JS'
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const cut = (a, b) => { const i = src.indexOf(a); const j = src.indexOf(b, i); if (i < 0 || j < 0) throw new Error("marker " + a); return src.slice(i, j); };
const lib = new Function(cut('const API = "/api/v1";', "const $ = ") +
  cut("function api(", "async function call(") + cut("function statusOf(", "async function changeMachine(") +
  cut("function txt(", "\n") + "\n" + cut("function addUserOf(", "function renderSurvey(") + "; return { api, statusOf, addUserOf, isAdded, logText };")();
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
ok("api of the centre itself", lib.api(null, "/state") === "/api/v1/state");
ok("api of a machine goes through the pass-through", lib.api("box-1", "/agents/abcd/console") === "/api/v1/machines/box-1/api/v1/agents/abcd/console");
ok("api encodes the machine name", lib.api("a/b c", "/state") === "/api/v1/machines/a%2Fb%20c/api/v1/state");
ok("off machine says off", lib.statusOf({ on: false }).text === "off");
ok("answering machine says answers", lib.statusOf({ on: true, state: {}, older: false, version: "0.12" }).text === "answers");
ok("state null, version present says key refused", lib.statusOf({ on: true, state: null, version: "0.12", error: "wrong key" }).text === "key refused");
ok("state null, no version says does not answer", lib.statusOf({ on: true, state: null, version: null, error: "timed out" }).text === "does not answer");
ok("old dashboard with no such path says older version", lib.statusOf({ on: true, state: null, version: "0.1", older: true, error: "no such path" }).text === "older version");
ok("survey: added with the user the centre signed in as", lib.addUserOf({ sign_in: "tz", users: [{ user: "agent", kit: "new" }] }) === "tz");
ok("survey: after root, the first user with the kit", lib.addUserOf({ sign_in: "root", users: [{ user: "a", kit: "none" }, { user: "b", kit: "new" }] }) === "b");
ok("survey: after root with no kit, the first user; with no user, agent", lib.addUserOf({ sign_in: "root", users: [{ user: "a", kit: "none" }] }) === "a" && lib.addUserOf({ sign_in: "root", users: [] }) === "agent");
ok("survey: a machine of an added address is added", lib.isAdded({ address: "192.0.2.5" }, [{ address: "http://192.0.2.5:8765" }]) && lib.isAdded({ address: "fd7a::5" }, [{ address: "http://[fd7a::5]:8765" }]));
ok("survey: another address, or a bad one, is not added", !lib.isAdded({ address: "192.0.2.6" }, [{ address: "http://192.0.2.5:8765" }, { address: "junk" }]));
ok("survey: a log line names the machine, its address and the error", lib.logText({ time: 1700000000, name: "box", address: "192.0.2.9", error: "Permission denied" }).endsWith("box (192.0.2.9): Permission denied"));
if (fail.length) process.exit(1);
JS
  node "$T/helpers.js" "$S" > "$T/helpers.out" 2>&1
  rc=$?
  cat "$T/helpers.out"
  check "helpers: address builder and state word on a fake document" $rc
  cat > "$T/tasks.js" <<'JS'
// the Tasks block of a host's card, built on fake elements: what is shown of a list the centre gave
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("const tasksPath = "), j = src.indexOf("// One change of the tasks", i);
if (i < 0 || j < 0) throw new Error("the tasks part is not found");
const el = (tag, props, kids) => { const n = { tag, props: props || {}, kids: (kids || []).filter((k) => k != null),
  append(...k) { this.kids.push(...k); }, addEventListener(kind, fn) { this["on" + kind] = fn; } };
  if (tag === "select" && n.kids.length) n.value = n.kids[0].props.value;   // as a browser: the first option is the chosen one
  return n; };
const agentsOf = {}, did = [], shows = [], drops = [];
const lib = new Function("el", "agentsOf", "knownAgents", "hostPath", "taskDo", "taskShow", "taskDrop", src.slice(i, j) + "; return { tasksPart, tasksPath, lasts };")(
  el, agentsOf, ["dev", "qa"], (h, rest) => "/hosts/" + h + rest, (...a) => did.push(a), (...a) => shows.push(a), (...a) => drops.push(a));
const text = (n) => typeof n === "string" ? n : n.kids.map(text).join(" ");
const all = (n, tag) => typeof n === "string" ? [] : (n.tag === tag ? [n] : []).concat(...n.kids.map((k) => all(k, tag)));
const part = (tasks, more) => { agentsOf["h|"] = Object.assign({ tasks }, more); return { tag: "div", props: {}, kids: lib.tasksPart("h", "") }; };
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
ok("tasks: how long, in a word", lib.lasts(5) === "5 s" && lib.lasts(600) === "10 min" && lib.lasts(7200) === "2 h" && lib.lasts(200000) === "2 d");
ok("tasks: the path of a host and of a machine", lib.tasksPath("h", "", "/run") === "/hosts/h/tasks/run" && lib.tasksPath("h", "m 1") === "/hosts/h/incus/instances/m%201/tasks");
ok("tasks: nothing before the list is read", part(undefined).kids.length === 0);
ok("tasks: a list not read says why", text(part({ error: "no answer" })).includes("are not read: no answer"));
ok("tasks: an older kit is said so", text(part({ kit: true, lists: false, projects: [] })).includes("keeps no tasks yet: update it"));
ok("tasks: with no kit there, nothing is said of tasks: the agents' part says there is no kit", part({ kit: false, lists: false, projects: [] }).kids.length === 0);
const list = { lists: true, projects: [
  { project: "web", run: "dev", done: 4, tasks: [
    { id: 2, state: "done", agent: "dev", goal: "the door", source: "", for: 50 },
    { id: 3, state: "asked", agent: "dev", goal: "the menu", source: "", for: 600, asked: "Red or blue?" },
    { id: 4, state: "given", agent: "dev", goal: "the lights", source: "", for: 5 },
    { id: 5, state: "failed", agent: "dev", goal: "the bar", source: "", for: 9 }] },
  { project: "api", run: "", done: 0, tasks: [{ id: 1, state: "open", agent: "", goal: "one", source: "", for: 0 }, { id: 2, state: "open", agent: "", goal: "two", source: "", for: 0 }] },
  { project: "old", run: "", done: 7, tasks: [{ id: 7, state: "done", agent: "dev", goal: "was", source: "", for: 99 }] }] };
let p = part(list);
const chips = all(p, "small").map((n) => [text(n), n.props.cls]);
ok("tasks: each task with its state, and how long one is given or has asked", JSON.stringify(chips) === JSON.stringify(
  [["asked 10 min", "chip warn"], ["given 5 s", "chip"], ["failed", "chip hot"], ["done", "chip"], ["open", "chip"], ["open", "chip"], ["done", "chip"]]));
const folded = all(p, "details").filter((d) => d.props["data-fid"].startsWith("t-done:"));
ok("tasks: the done ones are folded under their count, so what waits is seen first", folded.length === 2 && folded[0].props["data-fid"] === "t-done:h/:web"
  && text(all(folded[0], "summary")[0]) === "4 done, the last 1 shown" && text(all(folded[0], "li")[0]).includes("the door")
  && all(p, "ul").filter((u) => u.kids.some((k) => text(k).includes("the door"))).length === 1
  && all(folded[1], "summary").map(text).join() === "7 done, the last 1 shown" && text(p).includes("old no task waits"));
const asks = all(p, "form").filter((f) => f.props.cls === "ask");
ok("tasks: a task that asked shows what it asks, with a field for the answer", asks.length === 1 && text(all(asks[0], "pre")[0]) === "Red or blue?"
  && all(asks[0], "textarea").length === 1 && text(all(asks[0], "button")[0]) === "Answer, and the task goes on");
all(asks[0], "textarea")[0].value = "Blue.";
asks[0].onsubmit({ preventDefault() {} });
ok("tasks: the answer goes with its project and the task's number", JSON.stringify(did.pop().slice(0, 4)) === JSON.stringify(["h", "", "/answer", { project: "web", id: 3, text: "Blue." }]));
const buttons = all(p, "button").map(text);
ok("tasks: a project in a run can be given no next task; one with open tasks and no run can be given them; one with none has neither",
  buttons.filter((b) => b === "Give no next task").length === 1 && buttons.filter((b) => b === "Give the 2 open tasks, one after another").length === 1
  && all(p, "select").length === 1 && text(all(p, "select")[0]) === "dev qa" && buttons.filter((b) => b.startsWith("Give the") || b.startsWith("Give no")).length === 2);
const run = all(p, "button").find((b) => text(b).startsWith("Give the 2"));
all(p, "select")[0].value = "qa";
run.props.on();
ok("tasks: the open tasks are given to the agent chosen", JSON.stringify(did.pop().slice(0, 4)) === JSON.stringify(["h", "", "/run", { project: "api", agent: "qa" }]));
ok("tasks: a new task has a form, with the projects there offered", all(p, "datalist")[0].kids.map((o) => o.props.value).join() === "web,api,old" && buttons.includes("Add a task"));
p = part(list, { busy: true });
ok("tasks: while one change runs, no other can be sent; a task's file is still shown",
  all(p, "button").every((b) => (b.props.disabled === true) === !["Show", "Hide"].includes(text(b))) && all(p, "button").some((b) => text(b) === "Show"));
ok("tasks: a machine with no task says so, and still takes a new one", text(part({ lists: true, projects: [] })).includes("No task on h yet."));
p = part({ lists: true, more: 2, projects: [
  { project: "big", run: "", done: 0, more: 340, tasks: [{ id: 400, state: "asked", agent: "dev", goal: "the last", source: "", for: 5, asked: "Which?" }] },
  { project: "full", run: "", done: 0, more: 1, tasks: [] }] });
ok("tasks: a list too long says how many tasks and projects it left out, and where they are read; what asked is still shown and answered",
  text(p).includes("340 more tasks of big not listed here") && text(p).includes("kit task list big") && text(p).includes("1 more task of full not listed here")
  && text(p).includes("2 more projects have tasks not listed here") && !text(p).includes("no task waits")
  && all(p, "form").filter((f) => f.props.cls === "ask").length === 1
  && all(p, "button").filter((b) => text(b) === "Give the open tasks, one after another").length === 2);
// tasks kept elsewhere: taken into the kit's own list by the kit on the machine
p = part(list);
const take = all(p, "details").find((d) => d.props["data-fid"] === "t-take:h/");
const forms = all(take, "form"), field = (f, name) => all(f, "input").find((n) => n.props.name === name);
const fits = (input, value) => new RegExp("^(?:" + input.props.pattern + ")$", "v").test(value);   // as a browser reads a pattern
ok("tasks: a fold takes tasks from a list kept elsewhere: the open issues of a repository, the unticked boxes of a file", forms.length === 2
  && all(take, "button").map(text).join() === "Take the open issues,Take the unticked boxes"
  && text(take).includes("From a public repository only the issues of a label are taken")
  && field(forms[0], "project").props.required === "" && field(forms[0], "repo").props.required === undefined
  && field(forms[0], "label").props.maxlength === "50" && field(forms[1], "file").props.required === ""
  // one label: a comma or a double quote would be a list for gh, and an empty list is every issue; the repository as the centre takes it
  && field(forms[0], "label").props.pattern === '[^,"]*' && ["agent", "for agents", "it's"].every((x) => fits(field(forms[0], "label"), x))
  && [",", '""', "a,b"].every((x) => !fits(field(forms[0], "label"), x))
  && fits(field(forms[0], "repo"), "acme/web") && !fits(field(forms[0], "repo"), "a".repeat(40) + "/web"));
field(forms[0], "project").value = " web "; field(forms[0], "repo").value = " acme/web "; field(forms[0], "label").value = " for agents ";
forms[0].onsubmit({ preventDefault() {} });
let sent = did.pop();
ok("tasks: the issues are taken with the project, the repository and the label typed; what is said after is what the kit counted",
  JSON.stringify(sent.slice(0, 4)) === JSON.stringify(["h", "", "/issues", { project: "web", repo: "acme/web", label: "for agents" }])
  && sent[4]({ output: "kit task: acme/web has more open issues: the newest 500 were read\n500 tasks added (2 to 501)\n" })
    === "On h: kit task: acme/web has more open issues: the newest 500 were read; 500 tasks added (2 to 501)"
  && sent[4]({}) === "On h: the kit said nothing" && sent[5] === undefined);
field(forms[0], "repo").value = ""; field(forms[0], "label").value = "";
forms[0].onsubmit({ preventDefault() {} });
ok("tasks: with no repository typed, the project's own is asked for; with no label, every open issue",
  JSON.stringify(did.pop()[3]) === JSON.stringify({ project: "web", repo: "", label: "" }));
field(forms[1], "project").value = "web"; field(forms[1], "file").value = " web/tasks.md ";
forms[1].onsubmit({ preventDefault() {} });
sent = did.pop();
ok("tasks: the boxes are taken with the project and the file's path",
  JSON.stringify(sent.slice(0, 4)) === JSON.stringify(["h", "", "/boxes", { project: "web", file: "web/tasks.md" }]) && typeof sent[4] === "function");
p = part({ lists: true, projects: [{ project: "web", run: "", done: 0, tasks: [
  { id: 1, state: "open", agent: "", goal: "Issue 7: A door", source: "acme/web#7", for: 0 },
  { id: 2, state: "open", agent: "", goal: "4.1 The menu", source: "/home/agent/web/openspec/changes/menu/tasks.md: 4.1 The menu", for: 0 },
  { id: 3, state: "open", agent: "", goal: "plain", source: "", for: 0 }] }] });
const places = all(p, "span").filter((s) => (s.props.cls || "").split(" ").includes("src"));
ok("tasks: a task names where it is kept; a long place has its own line under the goal", places.length === 2 && text(places[0]) === "acme/web#7"
  && places[0].props.cls === "dim src" && places[1].props.cls === "dim src long" && text(places[1]).startsWith("/home/agent/web/"));
// one task: its file shown, the task given, the task dropped
p = part(list);
const rowOf = (pp, goal) => all(pp, "li").find((n) => n.kids.some((c) => typeof c !== "string" && c.props.cls === "grow" && text(c) === goal));
const acts = (pp, goal) => all(rowOf(pp, goal), "button").map((b) => [text(b), b.props["aria-label"], b.props.disabled === true]);
ok("tasks: what is done with one task goes by its state: each is shown; an open or a failed one is given; one that is not done is dropped",
  JSON.stringify(acts(p, "the menu")) === JSON.stringify([["Show", "Show the file of task 3 of web", false], ["Drop", "Drop task 3 of web", false]])
  && acts(p, "the lights").map((x) => x[0]).join() === "Show,Drop"
  && JSON.stringify(acts(p, "the bar")) === JSON.stringify([["Show", "Show the file of task 5 of web", false],
    ["Give to dev", "Give task 5 of web to the agent dev", false], ["Drop", "Drop task 5 of web", false]])
  && acts(p, "the door").map((x) => x[0]).join() === "Show"
  && JSON.stringify(acts(p, "one")) === JSON.stringify([["Show", "Show the file of task 1 of api", false],
    ["Give", "Give task 1 of api to the agent chosen for api", false], ["Drop", "Drop task 1 of api", false]])
  && all(rowOf(p, "one"), "button").find((b) => text(b) === "Drop").props.cls === "stop");
all(p, "select")[0].value = "qa";
all(rowOf(p, "two"), "button").find((b) => text(b) === "Give").props.on();
sent = did.pop();
all(rowOf(p, "the bar"), "button").find((b) => text(b) === "Give to dev").props.on();
ok("tasks: one open task is given to the agent chosen for its project; a failed one of a project in a run, to the run's agent",
  JSON.stringify(sent) === JSON.stringify(["h", "", "/give", { project: "api", id: 2, agent: "qa" }, "Task 2 of api is given to qa: a new session works it."])
  && JSON.stringify(did.pop()) === JSON.stringify(["h", "", "/give", { project: "web", id: 5, agent: "dev" }, "Task 5 of web is given to dev: a new session works it."]));
all(rowOf(p, "the lights"), "button").find((b) => text(b) === "Show").props.on();
all(rowOf(p, "the lights"), "button").find((b) => text(b) === "Drop").props.on();
ok("tasks: Show and Drop go with the place, the project and the task", JSON.stringify(shows.pop()) === JSON.stringify(["h", "", "web", 4])
  && JSON.stringify(drops.pop().slice(0, 2)) === JSON.stringify(["h", ""]) && did.length === 0);
p = part({ lists: true, projects: [{ project: "web", run: "", done: 0, tasks: [
  { id: 1, state: "failed", agent: "dev", goal: "fell", source: "", for: 3 },
  { id: 2, state: "broken", agent: "", goal: "no header between --- lines", source: "", for: 0 }] }] });
ok("tasks: a project whose only task failed still has the agent to give it to, and no button for open tasks; a task whose file the kit does not read has no button",
  all(p, "select").length === 1 && !all(p, "button").some((b) => text(b).startsWith("Give the"))
  && acts(p, "fell").map((x) => x[0]).join() === "Show,Give,Drop" && acts(p, "no header between --- lines").length === 0);
p = part(list, { shown: { "web:3": { text: "---\nid: 3\n---\nthe menu\n", cut: false }, "web:4": {}, "web:5": { error: "The kit on h did not show task 5 of web: no" },
  "api:1": { text: "its end", cut: true }, "web:2": { text: "the door's file" }, "web:99": { text: "not listed" } } });
const files = all(p, "li").filter((n) => n.props.cls === "shown");
const web = all(p, "ul").find((u) => u.kids.includes(rowOf(p, "the menu")));
ok("tasks: a task's file is under its row, as the kit keeps it: before the answer's form; a done one in its fold; one being read, one not read and one too long say so",
  files.length === 5 && web.kids.indexOf(files[0]) === web.kids.indexOf(rowOf(p, "the menu")) + 1 && (web.kids[web.kids.indexOf(files[0]) + 1].props.cls === "ask")
  && text(all(files[0], "pre")[0]) === "---\nid: 3\n---\nthe menu\n" && all(files[0], "pre")[0].props["aria-label"] === "The file of task 3 of web, as the kit on h keeps it"
  && all(files[0], "pre")[0].props.tabindex === "0" && all(files[0], "p").length === 0
  && text(files[1]) === "Reading task 4 of web on h..." && files[2].kids[0].props.cls === "note bad" && text(files[2]) === "The kit on h did not show task 5 of web: no"
  && text(files[3]) === "the door's file" && all(folded[0], "li").length === 1 && all(all(p, "details").find((d) => d.props["data-fid"] === "t-done:h/:web"), "li").length === 2
  && text(files[4]).startsWith("The file is too long for the page: this is its end. Whole, on the machine: kit task show api 1") && text(all(files[4], "pre")[0]) === "its end");
ok("tasks: the button of a shown file hides it, and says it is open", JSON.stringify(acts(p, "the menu")[0]) === JSON.stringify(["Hide", "Hide the file of task 3 of web", false])
  && all(rowOf(p, "the menu"), "button")[0].props["aria-expanded"] === "true" && all(rowOf(p, "two"), "button")[0].props["aria-expanded"] === "false");
// taskDo itself: what is said when the kit did it, and when it did not
const k = src.indexOf("async function taskDo("), l = src.indexOf("async function startAgent(", k);
if (k < 0 || l < 0) throw new Error("taskDo is not found");
const told = [], calls = [], asked = [], paints = [];
let answer = { return: 0, output: "2 tasks added (4 to 5)\n" }, yes = true;
const { taskDo, taskShow, taskDrop, readTask } = new Function("agentsOf", "call", "hostsSay", "paintHost", "loadAgents", "cleanForm", "tasksPath", "document", "window",
  src.slice(k, l) + "; return { taskDo, taskShow, taskDrop, readTask };")(
  agentsOf, async (...a) => { calls.push(a.slice(1).filter((x) => x !== undefined)); if (answer instanceof Error) throw answer; return answer; },
  (t, bad) => told.push([t, !!bad]), () => paints.push(JSON.stringify((agentsOf["h|"] || {}).shown || {})), async () => {}, () => {}, lib.tasksPath,
  { querySelectorAll: () => [] }, { confirm: (q) => { asked.push(q); return yes; } });
// the list read again: the files shown are read with it, one the list no longer names is forgotten
const m0 = src.indexOf("async function loadAgents("), m1 = src.indexOf("function toggleAgents(", m0);
if (m0 < 0 || m1 < 0) throw new Error("loadAgents is not found");
const reads = [], order = [], slow = [];
let listNow = list;
const loadAgents = new Function("agentsOf", "paintHost", "call", "agentsPath", "tasksPath", "readTask", src.slice(m0, m1) + "; return loadAgents;")(
  agentsOf, () => order.push("paint" + (agentsOf["h|"].loading ? " loading" : "")), async (m, method, path) => { if (path === "A") return { kit: true, sessions: [] }; if (listNow instanceof Error) throw listNow; return listNow; },
  () => "A", () => "T", (...a) => { reads.push(a); order.push("read " + a[2] + ":" + a[3]); return new Promise((r) => { slow.push(r); }); });
process.exitCode = 1;   // until the last line is reached: a wait that never ends empties node's loop, and node ends with no word
(async () => {
  agentsOf["h|"] = { tasks: list };
  await taskDo("h", "", "/issues", {}, (got) => "On h: " + got.output.trim());
  await taskDo("h", "", "/run", {}, "Given.");
  answer = { return: 1, said: "kit task: acme/open is public" };
  await taskDo("h", "", "/issues", {}, () => "never said");
  ok("tasks: what an import says is the kit's own count; a fixed word stays a word; a kit that refuses is told with its words",
    JSON.stringify(told) === JSON.stringify([["On h: 2 tasks added (4 to 5)", false], ["Given.", false], ["The kit on h did not do it: kit task: acme/open is public", true]]));
  // Show: the file read through the centre, kept under its row until it is hidden
  agentsOf["h|"] = { tasks: list }; calls.length = 0; paints.length = 0;
  answer = { return: 0, output: "---\nid: 3\n---\nthe menu\n", cut: false };
  await taskShow("h", "", "web", 3);
  const kept = JSON.stringify(agentsOf["h|"].shown), first = JSON.stringify(calls);
  await taskShow("h", "", "web", 3);
  ok("tasks: Show reads the task's file through the centre, and says it reads until it has it; Show again hides it and asks nothing",
    kept === JSON.stringify({ "web:3": { text: "---\nid: 3\n---\nthe menu\n", cut: false, error: "" } }) && first === JSON.stringify([["GET", "/hosts/h/tasks/web/3"]])
    && JSON.stringify(paints) === JSON.stringify(['{"web:3":{}}', kept, "{}"]) && calls.length === 1);
  answer = { return: 1, said: "kit task: no task 9 in web" };
  await taskShow("h", "", "web", 9);
  const refused = agentsOf["h|"].shown["web:9"].error;
  await taskShow("h", "", "web", 9);
  answer = new Error("the host does not answer");
  await taskShow("h", "", "web", 9);
  await taskShow("h", "m1", "web", 9);            // a place that was not read: nothing
  ok("tasks: a file the kit does not show, or a host that does not answer, is said under the row", refused === "The kit on h did not show task 9 of web: kit task: no task 9 in web"
    && agentsOf["h|"].shown["web:9"].error === "Task 9 of web is not read: the host does not answer" && agentsOf["h|m1"] === undefined);
  // Drop: asked first, with what becomes of the session that works the task
  agentsOf["h|"] = { tasks: list }; calls.length = 0; told.length = 0;
  answer = { return: 0, output: "task 4: given -> dropped\n" }; yes = false;
  await taskDrop("h", "", list.projects[0], list.projects[0].tasks[2]);
  const unsent = calls.length;
  yes = true;
  await taskDrop("h", "", list.projects[0], list.projects[0].tasks[2]);
  await taskDrop("h", "m1", { project: "api", run: "" }, { id: 7, state: "given", agent: "dev", source: "acme/web#7" });
  await taskDrop("h", "", { project: "api", run: "" }, { id: 1, state: "open", agent: "", source: "" });
  const common = " It leaves this list and is given to no agent; its file is kept there. The kit has no word that takes a drop back.";
  const closed = " web is in a run: the session this task was last given to is closed, if it is still open";
  ok("tasks: a drop is asked first and sent only after a yes; the question says what becomes of the session that works the task, and of what the task came from",
    unsent === 0 && asked.length === 4 && asked[0] === asked[1]
    && asked[1] === "Drop task 4 of web on h?" + common + closed + ", and the next open task of web, if there is one, is given to dev."
    && asked[2] === "Drop task 7 of api on m1?" + common + " The session that works it is not stopped, and what it answers is no longer written into the task:"
      + " stop it among the agents of m1. It came from acme/web#7: when tasks are taken from there again, it is a new task."
    && asked[3] === "Drop task 1 of api on h?" + common
    && JSON.stringify(calls) === JSON.stringify([["POST", "/hosts/h/tasks/drop", { project: "web", id: 4 }], ["POST", "/hosts/h/tasks/drop", { project: "api", id: 1 }]])
    && JSON.stringify(told[0]) === JSON.stringify(["Task 4 of web is dropped; its file is kept on h.", false]));
  // in a run the kit closes the session of a dropped task whatever its state; outside a run it closes none, and a task that asked has one
  asked.length = 0; yes = false;
  await taskDrop("h", "", list.projects[0], list.projects[0].tasks[1]);     // asked, in a run
  await taskDrop("h", "", list.projects[0], list.projects[0].tasks[3]);     // failed, in a run
  await taskDrop("h", "", { project: "web", run: "dev" }, { id: 8, state: "open", agent: "", source: "" });   // never given
  await taskDrop("h", "", { project: "api", run: "" }, { id: 3, state: "asked", agent: "dev", source: "" });
  await taskDrop("h", "", { project: "api", run: "" }, { id: 5, state: "failed", agent: "dev", source: "" });
  ok("tasks: the question of a drop names the session the kit closes in a run, for a task that asked or failed too, and promises no next task where none may be open",
    asked[0] === "Drop task 3 of web on h?" + common + closed + "." && asked[1] === "Drop task 5 of web on h?" + common + closed + "."
    && asked[2] === "Drop task 8 of web on h?" + common
    && asked[3] === "Drop task 3 of api on h?" + common + " The session that asked is not stopped: stop it among the agents of h."
    && asked[4] === "Drop task 5 of api on h?" + common + " The session it was last given to is not stopped, if it is still open: stop it among the agents of h.");
  // two readings of one file that answer out of order
  {
    let late;
    agentsOf["h|"] = { tasks: list, shown: { "web:3": {} } };
    answer = new Promise((r) => { late = r; });
    const older = readTask("h", "", "web", 3);
    answer = { return: 0, output: "the newer" };
    await readTask("h", "", "web", 3);
    late({ return: 0, output: "the older" });
    await older;
    const kept = agentsOf["h|"].shown["web:3"].text;
    answer = new Promise((r, no) => { late = no; });
    const cutOff = readTask("h", "", "web", 3);
    answer = { return: 0, output: "the newest" };
    await readTask("h", "", "web", 3);
    late(new Error("cut off"));
    await cutOff;
    ok("tasks: of two readings of one file the one asked last is shown, though the first answers or fails after it",
      kept === "the newer" && agentsOf["h|"].shown["web:3"].text === "the newest" && !agentsOf["h|"].shown["web:3"].error);
  }
  // the list read again
  agentsOf["h|"] = { tasks: list, shown: { "web:3": { text: "old" }, "web:99": { text: "gone" }, "api:1": {} } };
  await loadAgents("h", "");                      // it ends while the files are still being read: none of the two has come
  const again = JSON.stringify(reads), left = Object.keys(agentsOf["h|"].shown).join(), free = agentsOf["h|"].loading === false;
  const before = order.join(); slow.shift()(); await new Promise((r) => setTimeout(r, 0));
  const after = order.slice(before.split(",").length).join();
  listNow = new Error("no answer"); reads.length = 0;
  await loadAgents("h", "");
  ok("tasks: with each reading of the list the files shown are read anew, and one the list no longer names is forgotten; a list that is not read forgets nothing",
    again === JSON.stringify([["h", "", "web", 3], ["h", "", "api", 1]]) && left === "web:3,api:1"
    && reads.length === 0 && Object.keys(agentsOf["h|"].shown).join() === "web:3,api:1" && agentsOf["h|"].tasks.error === "no answer");
  ok("tasks: the list is shown before the files are read anew, and a file that is slow to come holds neither the list nor the other files; each is painted when it comes",
    free && before === "paint loading,paint,read web:3,read api:1" && after === "paint");
  process.exitCode = fail.length ? 1 : 0;
})();
JS
  node "$T/tasks.js" "$S" > "$T/tasks.out" 2>&1
  rc=$?
  cat "$T/tasks.out"
  check "tasks: the block of a machine's tasks, built on fake elements" $rc
  cat > "$T/create.js" <<'JS'
// Create agent on a fake document: the places offered, a place that goes, the answer asked each time, one start at a time
process.exitCode = 1;   // until the last line is reached: a wait that never ends empties node's loop, and node ends with no word
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("// Create agent: one form for every place"), j = src.indexOf("async function stopAgent(", i);
const k = src.indexOf("async function startAgent("), l = src.indexOf("// Create agent: one form", k);
if (i < 0 || j < 0 || k < 0 || l < 0) throw new Error("the Create agent part is not found");
const el = (tag, props, kids) => ({ tag, props: props || {}, value: (props || {}).value, textContent: (kids || []).join("") });
const node = (more) => Object.assign({ hidden: true, textContent: "", attrs: {}, on: {}, children: [],
  setAttribute(n, v) { this.attrs[n] = v; }, addEventListener(kind, fn) { this.on[kind] = fn; } }, more);
const select = () => node({ options: [], shown: "",
  replaceChildren(...o) { this.options = o; this.shown = o.length ? o[0].value : ""; },
  get value() { return this.shown; }, set value(v) { this.shown = this.options.some((o) => o.value === v) ? v : ""; } });
const go = { disabled: false };
const form = node({ valid: true, wasReset: 0, elements: { place: select(), agent: select(), project: node({ value: "web", focus() {} }) },
  checkValidity() { return this.valid; }, reportValidity() { said.push(["invalid"]); }, querySelector() { return go; }, reset() { this.wasReset++; } });
const ids = { "agent-new": form, "agent-new-box": node(), "agent-new-open": node(), "agent-new-close": node(), "agent-new-gone": node(), "hosts-list": node() };
const said = [], asked = [], sent = [], agentsOf = {}, hostLive = {}, hostList = [];
let answer = () => ({ sessions: [], kit: true });          // what the centre says of a place's agents
let start = async () => ({ return: 0 });                   // what the centre says of a start
const lib = new Function("$", "el", "hostList", "hostLive", "knownAgents", "agentsOf", "hostsSay", "loadAgents", "paintHost", "call", "agentsPath", "cleanForm", "document",
  src.slice(k, l) + src.slice(i, j) + "; return { agentPlaces, agentNewFill, agentNewSend, agentNewShow, startAgent };")(
  (id) => ids[id], el, hostList, hostLive, ["dev"], agentsOf, (text, bad) => said.push([text, !!bad]),
  async (host, machine) => { asked.push(host + "|" + machine); const got = answer(host, machine);
    agentsOf[host + "|" + machine] = Object.assign(agentsOf[host + "|" + machine] || {}, { sessions: got.sessions || [], kit: !!got.kit, error: got.error || "" }); },
  () => {}, (m, method, path, body) => { sent.push([method, path, body]); return start(); }, (h, m) => "/agents/" + h + "/" + m, () => {}, { querySelectorAll: () => [] });
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
const reached = (more) => ({ d: { reached: Object.assign({ ok: true, kit: true, claude: "in", github: "in" }, more), trusted: { ok: true, trusted: true } }, machines: [] });
const place = form.elements.place, texts = () => place.options.map((o) => o.textContent);
(async () => {
  hostList.push({ name: "h1", provider: "" }, { name: "new", provider: "incus" }, { name: "h3", provider: "" }, { name: "h4", provider: "" });
  hostLive.h1 = reached({});
  hostLive.new = Object.assign(reached({ claude: "out", github: "late" }), { machines: [{ name: "m1", status: "Running" }, { name: "m2", status: "Stopped" }] });
  hostLive.h3 = reached({ kit: false });
  hostLive.h4 = { d: { reached: { ok: false, error: "no answer" } }, machines: [] };
  lib.agentNewShow(true);
  ok("create: the places are the hosts with the kit, the running machines and a new machine on an Incus; a sign-in that is missing is said, a machine's is said to be unchecked",
    JSON.stringify(texts()) === JSON.stringify(["h1", "new (Claude is not signed in, GitHub's sign-in is not known)", "m1, a machine of new (its sign-ins are not checked)", "a new machine on new"])
    && place.value === JSON.stringify({ host: "h1", machine: "" }) && ids["agent-new-gone"].hidden === true);

  // a host named "new" is a host like another: its own place starts an agent there, and its machine is its machine
  place.value = JSON.stringify({ host: "new", machine: "" });
  await lib.agentNewSend();
  ok("create: a host named new is a place like another", JSON.stringify(sent.pop()) === JSON.stringify(["POST", "/agents/new/", { project: "web", agent: "" }])
    && said.some((x) => x[0] === "An agent is started in web on new.") && form.wasReset === 1);
  place.value = JSON.stringify({ host: "new", machine: "m1" });
  await lib.agentNewSend();
  ok("create: a machine of that host is started in, not made", JSON.stringify(sent.pop()) === JSON.stringify(["POST", "/agents/new/m1", { project: "web", agent: "" }]));

  // the answer is asked each time: a machine that had no kit is asked again after the kit was put there
  answer = () => ({ kit: false }); asked.length = 0; sent.length = 0; said.length = 0;
  lib.agentNewShow(true); place.value = JSON.stringify({ host: "new", machine: "m1" });
  await lib.agentNewSend();
  const first = [said[said.length - 1][0], sent.length];
  answer = () => ({ kit: true, sessions: [] });
  await lib.agentNewSend();
  ok("create: what was read of a place before is not trusted: it is asked again at each start", JSON.stringify(first) === JSON.stringify(["No kit on m1 yet: install it first.", 0])
    && asked.filter((x) => x === "new|m1").length >= 2 && sent.length === 1 && sent[0][1] === "/agents/new/m1");
  answer = () => ({ error: "no answer" }); sent.length = 0;
  lib.agentNewShow(true); place.value = JSON.stringify({ host: "h1", machine: "" });
  await lib.agentNewSend();
  answer = () => ({ kit: true, sessions: [] });
  await lib.agentNewSend();
  ok("create: a host that was not reached once is asked again, and the agent starts", said.some((x) => x[0] === "The agents of h1 are not read: no answer" && x[1]) && sent.length === 1);

  // a place that goes is never changed for another one
  lib.agentNewShow(true); place.value = JSON.stringify({ host: "new", machine: "m1" });
  hostLive.new.machines[0].status = "Stopped";
  lib.agentNewFill();
  sent.length = 0; said.length = 0;
  await lib.agentNewSend();
  ok("create: a place that is gone leaves no place chosen, says which went, and nothing is sent until the owner chooses",
    place.value === "" && texts()[0] === "choose where it runs" && ids["agent-new-gone"].hidden === false
    && ids["agent-new-gone"].textContent.startsWith("m1 is no place for an agent now") && sent.length === 0 && JSON.stringify(said) === JSON.stringify([["invalid"]]));
  lib.agentNewFill();
  ok("create: it stays so over the next repaint", place.value === "" && ids["agent-new-gone"].hidden === false);
  place.value = JSON.stringify({ host: "h1", machine: "" });
  place.on.change({ target: place });
  lib.agentNewFill();
  ok("create: once a place is chosen the word goes", place.value === JSON.stringify({ host: "h1", machine: "" }) && ids["agent-new-gone"].hidden === true && texts()[0] === "h1");

  // one start at a time: the button is off while one runs, and a start on a place whose own start runs is said
  let let_go; start = () => new Promise((done) => { let_go = () => done({ return: 0 }); });
  sent.length = 0; said.length = 0;
  const one = lib.agentNewSend();
  await new Promise((r) => setTimeout(r, 10));
  const off = go.disabled, again = await lib.startAgent("h1", "", "web", "");
  ok("create: while a start runs the button is off, and another start there is refused with a word", off === true && again === false && sent.length === 1
    && said.some((x) => x[0] === "A start or a stop is running on h1: wait for its end." && x[1]));
  let_go(); await one;
  ok("create: when it ends the button is on again", go.disabled === false);

  // a new machine: the host's own form is opened, nothing is started
  const make = { open: false, querySelector: (q) => q === "summary" ? { textContent: "Make a machine" } : { focus() { make.focused = true; } }, scrollIntoView() {} };
  ids["hosts-list"].children = [{ dataset: { host: "new" }, querySelectorAll: () => [make] }];
  lib.agentNewShow(true); place.value = JSON.stringify({ make: "new" }); sent.length = 0;
  await lib.agentNewSend();
  ok("create: a new machine opens its host's form to make it, and starts nothing", make.open === true && make.focused === true && sent.length === 0
    && said[said.length - 1][0].startsWith("Make the machine on new with the kit in it."));
  process.exitCode = fail.length ? 1 : 0;
})().catch((e) => { console.log("FAIL - " + e.stack); process.exit(1); });
JS
  node "$T/create.js" "$S" > "$T/create.out" 2>&1
  rc=$?
  cat "$T/create.out"
  check "create: the Create agent form, run on a fake document" $rc
  cat > "$T/projects.js" <<'JS'
// The Projects page on fake elements: the projects of every host in one list, each with its host, and what is not in it
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("const TASK_STATES = "), j = src.indexOf("// projects:end", i);
if (i < 0 || j < 0) throw new Error("the projects part is not found");
const el = (tag, props, kids) => ({ tag, props: props || {}, kids: (kids || []).filter((k) => k != null) });
const shown = [], asked = [];
const lib = new Function("el", "showPlace", "askPlaces", src.slice(i, j) + "; return { projectRows, projectWords, projectRow, projectsRest };")(
  el, (...a) => shown.push(a), (p) => asked.push(p));
const text = (n) => typeof n === "string" ? n : n.kids.map(text).join(" ");
const all = (n, tag) => typeof n === "string" ? [] : (n.tag === tag ? [n] : []).concat(...n.kids.map((k) => all(k, tag)));
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
const hosts = [{ name: "box", access: "ssh" }, { name: "lab", access: "local", provider: "incus" }, { name: "far", access: "ssh" },
  { name: "bare", access: "ssh" }, { name: "new", access: "ssh" }, { name: "maker", provider: "incus" }];
const live = {
  box: { d: { reached: { ok: true, kit: true } }, machines: [], error: "" },
  lab: { d: { reached: { ok: true, kit: true } }, error: "", machines: [{ name: "m1", status: "Running" }, { name: "m2", status: "Stopped" },
    { name: "m3", status: "Running" }, { name: "m4", status: "Running" }] },
  far: { d: { reached: { ok: false, error: "timed out" } }, machines: [], error: "" },
  bare: { d: { reached: { ok: true, kit: false } }, machines: [], error: "" },
  maker: { d: {}, machines: [], error: "Incus does not answer" },
};   // the host new is not read yet
const tasks = (projects, more) => ({ lists: true, projects, more: more || 0 });
const agents = {
  "box|": { kit: true, error: "", sessions: [{ id: "a1", project: "web" }, { id: "a2", project: "web" }, { id: "a3", project: "api" }],
    tasks: tasks([{ project: "web", done: 12, more: 0, tasks: [{ state: "open" }, { state: "open" }, { state: "given" }, { state: "done" }] },
      { project: "docs", done: 0, more: 0, tasks: [] }]) },
  "lab|": { kit: true, error: "", sessions: [], tasks: tasks([{ project: "web", done: 0, more: 3, tasks: [{ state: "asked" }, { state: "failed" }] }], 2) },
  "lab|m1": { kit: true, error: "", sessions: [{ id: "b1", project: "shop" }], tasks: { error: "no answer in 20 s" } },
  "lab|m3": { kit: false, error: "", sessions: [], tasks: { kit: false } },
};
const got = lib.projectRows(hosts, live, agents);
ok("projects: the projects of every host and of each machine that was asked, one row for a project on a place",
  got.rows.map((r) => r.project + "@" + r.where).join() === "web@lab,web@box,api@box,shop@m1 on lab,docs@box");
ok("projects: a project of the same name on two hosts is two rows, each with its host",
  got.rows.filter((r) => r.project === "web").map((r) => r.host + "/" + r.machine).join() === "lab/,box/");
ok("projects: what asks the owner comes first, then what is given, then what runs", got.rows[0].asked === 1 && got.rows[1].given === 1 && got.rows[2].agents === 1);
ok("projects: the words of a row: the agents that run and the tasks by their state",
  lib.projectWords(got.rows[1]) === "2 agents run, 1 given, 2 open, 12 done" && lib.projectWords(got.rows[0]) === "no agent runs, 1 failed, 3 more not listed"
  && lib.projectWords(got.rows[2]) === "1 agent runs" && lib.projectWords(got.rows[4]) === "no agent runs, no task");
ok("projects: what is not in the list is said: a host not reached, with no kit, not read yet, an Incus that fails, tasks not read, a list cut short",
  JSON.stringify(got.unread) === JSON.stringify(["lab: 2 more projects, the list of its tasks is too long.", "m1 on lab: its tasks are not read: no answer in 20 s",
    "far: the centre does not reach it: timed out", "bare: no kit there yet.", "new: being asked.", "maker: its machines are not read: Incus does not answer"]));
ok("projects: a running machine that was not asked is offered to be asked; a stopped one and one with no kit are left out",
  JSON.stringify(got.toAsk) === JSON.stringify([{ host: "lab", machine: "m4" }]));
const row = lib.projectRow(got.rows[0]), far = lib.projectRow(got.rows[3]);
const chips = (n) => all(n, "small").map((c) => [text(c), c.props.cls].join("|")).join();
ok("projects: a row names the project, its host, and how many of its tasks ask the owner", text(all(row, "strong")[0]) === "web"
  && chips(row) === "lab|chip,1 task asks you|chip warn" && chips(far) === "m1 on lab|chip");
const show = all(far, "button")[0];
show.props.on();
ok("projects: a row's button shows the project on its host, the machine's part opened", text(show) === "Show on its host"
  && show.props["aria-label"] === "Show shop on m1 on lab" && show.props["data-fid"] === "p-show:lab/m1:shop" && JSON.stringify(shown) === '[["lab","m1"]]');
const rest = { tag: "div", props: {}, kids: lib.projectsRest(got.unread, got.toAsk) };
const ask = all(rest, "button")[0];
ask.props.on();
ok("projects: under the list: the machines not asked with one button, and what is not in the list", text(ask) === "Ask it"
  && text(rest).includes("A running machine was not asked for its projects: m4 on lab.") && text(rest).includes("Not in this list")
  && all(rest, "li").length === 6 && JSON.stringify(asked) === '[[{"host":"lab","machine":"m4"}]]');
const two = { tag: "div", props: {}, kids: lib.projectsRest([], [{ host: "lab", machine: "m4" }, { host: "lab", machine: "m5" }]) };
ok("projects: two machines not asked are named together", text(two).includes("2 running machines were not asked for their projects: m4 on lab, m5 on lab.")
  && text(all(two, "button")[0]) === "Ask them" && all(two, "li").length === 0);
// a row's button and the button of the machines not asked: what each does
const m = src.indexOf("async function askPlaces("), n = src.indexOf('$("projects-refresh")', m);
if (m < 0 || n < 0) throw new Error("askPlaces and showPlace are not found");
const state = { "lab|m1": { open: false }, "box|": { open: true } }, painted = [], read = [], loc = { hash: "#/projects" };
const card = { dataset: { host: "lab" }, setAttribute(k, v) { this[k] = v; }, focus() { this.focused = true; }, scrollIntoView() { this.seen = true; } };
const act = new Function("agentsOf", "paintHost", "showPage", "loadAgents", "location", "$", src.slice(m, n) + "; return { askPlaces, showPlace };")(
  state, (h) => painted.push(h), () => painted.push("page " + loc.hash), async (h, mc, unopened) => read.push([h, mc, unopened]), loc,
  () => ({ children: [{ dataset: { host: "box" } }, card] }));
act.showPlace("lab", "m1");
ok("projects: Show on its host opens the machine's part, goes to Hosts and gives the host's card the focus", state["lab|m1"].open === true
  && painted.join() === "lab,page #/hosts" && loc.hash === "#/hosts" && card.focused === true && card.seen === true && card.tabindex === "-1");
painted.length = 0; act.showPlace("gone", "");
ok("projects: a place whose host left the list goes to Hosts and breaks nothing", painted.join() === "page #/hosts");
const none = lib.projectRows([], {}, {});
ok("projects: no host gives an empty list and nothing under it", none.rows.length === 0 && none.unread.length === 0 && none.toAsk.length === 0
  && lib.projectsRest([], []).length === 0);
process.exitCode = 1;   // until the last line is reached
(async () => {
  await act.askPlaces([{ host: "lab", machine: "m4" }, { host: "lab", machine: "m5" }]);
  ok("projects: the machines not asked are asked one after another, their part on Hosts left closed",
    JSON.stringify(read) === '[["lab","m4",true],["lab","m5",true]]');
  process.exitCode = fail.length ? 1 : 0;
})();
JS
  node "$T/projects.js" "$S" > "$T/projects.out" 2>&1
  rc=$?
  cat "$T/projects.out"
  check "projects: the Projects page, built on fake elements" $rc
  cat > "$T/hostrows.js" <<'JS'
// The hosts' rows on Hosts (4.6, decision 11), on fake elements: each host with its kind, address, state and projects
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("const TASK_STATES = "), j = src.indexOf("// projects:end", i);
if (i < 0 || j < 0 || src.indexOf("function hostRows(", i) > j) throw new Error("the hosts' rows are not found in the projects part");
const el = (tag, props, kids) => ({ tag, props: props || {}, kids: (kids || []).filter((k) => k != null) });
const shown = [];
const lib = new Function("el", "showPlace", "askPlaces", src.slice(i, j) + "; return { hostRows, hostRow };")(el, (...a) => shown.push(a), () => {});
const text = (n) => typeof n === "string" ? n : n.kids.map(text).join(" ");
const all = (n, tag) => typeof n === "string" ? [] : (n.tag === tag ? [n] : []).concat(...n.kids.map((k) => all(k, tag)));
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
const hosts = [{ name: "box", access: "ssh", user: "agent", address: "192.0.2.5", port: 2222 },
  { name: "lab", access: "local", provider: "incus", url: "https://192.0.2.9:8443" }, { name: "far", access: "ssh", user: "agent", address: "192.0.2.6" },
  { name: "bare", access: "ssh", user: "agent", address: "192.0.2.7" }, { name: "new", access: "ssh", user: "agent", address: "192.0.2.8" },
  { name: "maker", provider: "incus", url: "https://192.0.2.10:8443" }, { name: "shut", provider: "incus", url: "https://192.0.2.11:8443" }];
const trusted = { enroll: { ok: true }, trusted: { ok: true, trusted: true } };
const live = {
  box: { d: { reached: { ok: true, kit: true } }, machines: [], error: "" },
  lab: { d: Object.assign({ reached: { ok: true, kit: true } }, trusted), error: "",
    machines: [{ name: "m1", status: "Running" }, { name: "m2", status: "Stopped" }, { name: "m3", status: "Running" }] },
  far: { d: { reached: { ok: false, error: "timed out" } }, machines: [], error: "" },
  bare: { d: { reached: { ok: true, kit: false } }, machines: [], error: "" },
  maker: { d: { enroll: { ok: true }, trusted: { ok: true, trusted: false } }, machines: [], error: "" },
  shut: { d: null, machines: [], error: "no answer" },
};   // the host new is not read yet
const agents = {
  "box|": { kit: true, error: "", sessions: [{ id: "a1", project: "web" }, { id: "a2", project: "web" }, { id: "a3", project: "api" }], tasks: null },
  "lab|": { kit: true, error: "", sessions: [], tasks: null },
  "lab|m1": { kit: true, error: "", sessions: [{ id: "b1", project: "shop" }], tasks: null },
};
const rows = lib.hostRows(hosts, live, agents);
ok("host rows: one row a host, in the list's order", rows.map((r) => r.name).join() === "box,lab,far,bare,new,maker,shut");
ok("host rows: each host's kind and address", rows.map((r) => r.kind + "|" + r.address).join(";") === "over ssh|agent@192.0.2.5:2222;"
  + "this machine, Incus: makes machines|192.0.2.9:8443;over ssh|agent@192.0.2.6;over ssh|agent@192.0.2.7;over ssh|agent@192.0.2.8;"
  + "Incus: makes machines|192.0.2.10:8443;Incus: makes machines|192.0.2.11:8443");
ok("host rows: each host's state, a chip each: reached with the kit, its machines, not reached, no kit, being asked, not let in, not read",
  rows.map((r) => r.state.map((x) => x.text + "/" + x.cls).join("+")).join(";") === "the kit is there/chip;the kit is there/chip+2 of 3 machines run/chip;"
  + "not reached/chip hot;no kit yet/chip warn;being asked/chip;not let in yet/chip warn;not read/chip hot");
ok("host rows: a host's projects, of its machines too, and its agents", rows[0].projects.join() === "api,web" && rows[0].agents === 3
  && rows[1].projects.join() === "shop in m1" && rows[1].agents === 1 && rows[2].projects.length === 0 && rows[2].read === false);
const box = lib.hostRow(rows[0]), lab = lib.hostRow(rows[1]), far = lib.hostRow(rows[2]);
ok("host rows: a row's words", text(box).includes("box") && text(box).includes("agent@192.0.2.5:2222") && text(box).includes("api, web; 3 agents run")
  && text(lab).includes("shop in m1; 1 agent runs") && all(far, "small").map((c) => c.props.cls).join() === "chip hot" && !text(far).includes("no agent"));
const quiet = lib.hostRow(lib.hostRows([{ name: "q", access: "local" }], { q: { d: { reached: { ok: true, kit: true } }, machines: [], error: "" } },
  { "q|": { kit: true, error: "", sessions: [], tasks: null } })[0]);
ok("host rows: a host read with no agent and no task says so", text(quiet).includes("no agent runs, no task"));
const show = all(lab, "button")[0];
show.props.on();
ok("host rows: Show opens the host's card on Hosts", text(show) === "Show" && show.props["data-fid"] === "h-show:lab"
  && show.props["aria-label"] === "Show the host lab: its machines, agents and tasks" && JSON.stringify(shown) === '[["lab",""]]');
ok("host rows: no host, no row", lib.hostRows([], {}, {}).length === 0);
process.exitCode = fail.length ? 1 : 0;
JS
  node "$T/hostrows.js" "$S" > "$T/hostrows.out" 2>&1
  rc=$?
  cat "$T/hostrows.out"
  check "host rows: the hosts as rows on Hosts, built on fake elements" $rc
  cat > "$T/autostart.js" <<'JS'
// Which projects start with the machine (4.14), on fake elements: read when opened, set for one project, run now
process.exitCode = 1;   // until the last line is reached
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("// The projects that start with the machine"), j = src.indexOf("// autostart:end", i);
if (i < 0 || j < 0) throw new Error("the autostart part is not found");
const el = (tag, props, kids) => ({ tag, props: props || {}, kids: (kids || []).filter((k) => k != null), on: {},
  addEventListener(kind, fn) { this.on[kind] = fn; }, append(...k) { this.kids.push(...k.filter((x) => x != null)); } });
const text = (n) => typeof n === "string" ? n : n.kids.map(text).join(" ");
const all = (n, tag) => typeof n === "string" ? [] : (n.tag === tag ? [n] : []).concat(...n.kids.map((k) => all(k, tag)));
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
const sent = [], said = [], painted = [], agentsRead = [];
let answer = {};
const call = async (machine, method, path, body) => { sent.push([method, path, body]); return typeof answer === "function" ? answer(method, path) : answer; };
const agentsOf = { "box|": { open: true, sessions: [], kit: true }, "lab|m1": { open: true, sessions: [], kit: true } };
const hostPath = (name, rest) => "/hosts/" + encodeURIComponent(name) + (rest || "");
const asked = [];
let yes = false;
const window = { confirm: (q) => { asked.push(q); return yes; } };
const lib = new Function("el", "call", "paintHost", "hostsSay", "agentsOf", "hostPath", "loadAgents", "window",
  src.slice(i, j) + "; return { autostartPath, loadAutostart, autostartDo, autostartPart };")(
  el, call, (h) => painted.push(h), (t, bad) => said.push([t, !!bad]), agentsOf, hostPath, async (h, m) => agentsRead.push([h, m]), window);
const button = (n, words) => all(n, "button").find((b) => text(b) === words);
const LIST = { ok: true, kit: true, lists: true, agents: ["dev", "design", "qa"],
  projects: [{ project: "web", autostart: false }, { project: "api", autostart: true }, { project: "docs", autostart: ["dev", "design"] },
    { project: "one", autostart: ["qa"] }] };
(async () => {
  let [box] = lib.autostartPart("box", "");
  ok("autostart: a part that folds, not read until it is opened", box.tag === "details" && text(box.kids[0]) === "Starts with the machine"
    && text(box).includes("when this is opened") && sent.length === 0);
  answer = LIST;
  box.open = true; box.on.toggle();
  await new Promise((r) => setTimeout(r, 0));
  ok("autostart: opened, it is read from the kit on the host", JSON.stringify(sent) === '[["GET","/hosts/box/autostart",null]]');
  box.on.toggle();   // a repaint opens the new part again: it is not read again
  ok("autostart: a repaint of an open part does not read it again", sent.length === 1);
  ok("autostart: inside a machine, its path is the machine's", lib.autostartPath("lab", "m1") === "/hosts/lab/incus/instances/m1/autostart"
    && lib.autostartPath("lab", "", "/run") === "/hosts/lab/autostart/run");
  [box] = lib.autostartPart("box", "");
  const li = all(box, "li"), row = (name) => li.find((x) => text(x.kids[0]) === name);
  ok("autostart: each project of the kit's config with its autostart", li.length === 4 && text(row("web")).includes("off")
    && text(row("api")).includes("starts, as its own agent") && text(row("docs")).includes("starts as") && text(row("docs")).includes("dev ×"));
  const pick = all(row("web"), "select")[0];
  ok("autostart: a project that is off is offered its own agent or one of the kit's", all(pick, "option").map((o) => o.props.value).join() === ",dev,design,qa"
    && !button(row("web"), "No more"));
  sent.length = 0; answer = (m) => m === "POST" ? { ok: true, return: 0, output: "" } : LIST;
  pick.value = ""; await button(row("web"), "Start it with the machine").props.on();
  pick.value = "qa"; await button(row("web"), "Start it with the machine").props.on();
  await button(row("api"), "No more").props.on();
  await button(row("docs"), "dev ×").props.on();
  await button(row("one"), "qa ×").props.on();
  const more = all(row("docs"), "select")[0];
  ok("autostart: a list of agents is offered only the agents not in it", all(more, "option").map((o) => o.props.value).join() === "qa");
  more.value = "qa"; await button(row("docs"), "Add").props.on();
  await button(row("docs"), "No more").props.on();
  const posts = sent.filter((x) => x[0] === "POST").map((x) => x[1] + " " + JSON.stringify(x[2]));
  ok("autostart: on with the project's own agent, on as one agent, off, one agent taken off, the last one taken off is off, one added",
    JSON.stringify(posts) === JSON.stringify(["/hosts/box/autostart " + JSON.stringify({ project: "web", autostart: true }),
      "/hosts/box/autostart " + JSON.stringify({ project: "web", autostart: ["qa"] }), "/hosts/box/autostart " + JSON.stringify({ project: "api", autostart: false }),
      "/hosts/box/autostart " + JSON.stringify({ project: "docs", autostart: ["design"] }), "/hosts/box/autostart " + JSON.stringify({ project: "one", autostart: false }),
      "/hosts/box/autostart " + JSON.stringify({ project: "docs", autostart: ["dev", "design", "qa"] }), "/hosts/box/autostart " + JSON.stringify({ project: "docs", autostart: false })]));
  ok("autostart: each change is said and the list read again", sent.filter((x) => x[0] === "GET").length === 7 && said[0][0] === "web starts with box." && said[0][1] === false
    && said[1][0] === "web starts with box, as qa." && said[3][0] === "docs starts without dev." && said[4][0] === "one starts no more with box.");
  sent.length = 0; said.length = 0; answer = (m) => m === "POST" ? { ok: true, return: 0, output: "kit autostart: web\nstarted ab12; open it: kit attach ab12\n" } : LIST;
  [box] = lib.autostartPart("box", "");
  button(box, "Start them now").props.on();
  await new Promise((r) => setTimeout(r, 0));
  ok("autostart: Start them now asks first, naming the host and the projects marked; a no starts nothing",
    JSON.stringify(asked) === JSON.stringify(["Start the sessions of api, docs, one on box? A project with a session running is left."]) && sent.length === 0 && said.length === 0);
  yes = true;
  await button(box, "Start them now").props.on();
  for (let k = 0; k < 20 && !agentsRead.length; k++) await new Promise((r) => setTimeout(r, 0));
  ok("autostart: Start them now runs the kit's autostart there, says what it said and reads the agents again",
    sent[0][0] === "POST" && sent[0][1] === "/hosts/box/autostart/run" && sent[0][2] === undefined
    && said[0][0] === "On box: kit autostart: web; started ab12; open it: kit attach ab12" && JSON.stringify(agentsRead) === '[["box",""]]');
  said.length = 0; answer = (m) => m === "POST" ? { ok: true, return: 2, said: "kit autostart: no project gone in the config" } : LIST;
  await lib.autostartDo("box", "", "", { project: "gone", autostart: true }, "never");
  ok("autostart: a kit that says no is told with its words", said[0][0] === "The kit on box did not do it: kit autostart: no project gone in the config" && said[0][1] === true);
  agentsOf["box|"].autostart.got = Object.assign({}, LIST, { lists: false });
  ok("autostart: an older kit is said so", text(lib.autostartPart("box", "")[0]).includes("does not say which projects start with the machine: update it."));
  agentsOf["box|"].autostart.got = Object.assign({}, LIST, { projects: [] });
  [box] = lib.autostartPart("box", "");
  ok("autostart: no project in the config: said so, and nothing to start", text(box).includes("a project is in it once it was started there") && button(box, "Start them now").props.disabled === true);
  answer = () => { throw new Error("no answer in 20 s"); };
  sent.length = 0; await lib.loadAutostart("lab", "m1");
  ok("autostart: inside a machine it is read through the machine; a read that fails is said, with Read again", sent[0][1] === "/hosts/lab/incus/instances/m1/autostart"
    && text(lib.autostartPart("lab", "m1")[0]).includes("is not read: no answer in 20 s") && !!button(lib.autostartPart("lab", "m1")[0], "Read again"));
  process.exitCode = fail.length ? 1 : 0;
})().catch((e) => { console.log("FAIL - " + e.stack); process.exit(1); });
JS
  node "$T/autostart.js" "$S" > "$T/autostart.out" 2>&1
  rc=$?
  cat "$T/autostart.out"
  check "autostart: which projects start with the machine, built on fake elements" $rc
  cat > "$T/chat.js" <<'JS'
// a session's chat and Restart on fake elements (decision 22): what is read and sent, through which routes, what is said
process.exitCode = 1;   // until the last line is reached: a wait that never ends empties node's loop, and node ends with no word
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("// A restart is asked first"), j = src.indexOf("async function removeHost(", i);
if (i < 0 || j < 0) throw new Error("the chat part is not found");
const el = (tag, props, kids) => ({ tag, props: props || {}, kids: (kids || []).filter((k) => k != null),
  append(...k) { this.kids.push(...k); }, addEventListener(kind, fn) { this["on" + kind] = fn; } });
const agentsOf = {}, calls = [], told = [], asked = [], timers = [], loads = [], onScreen = [], fidNodes = [];
let answer = { return: 0 }, yes = true;
const page = { querySelectorAll: (q) => q === "[data-chat]" ? onScreen.map((k) => ({ dataset: { chat: k }, querySelector: () => ({ replaceWith() {} }) }))
  : q === "[data-fid]" ? fidNodes : [], hidden: false, body: { dataset: { page: "hosts" } } };
const lib = new Function("el", "agentsOf", "call", "agentsPath", "hostsSay", "paintHost", "loadAgents", "document", "window", "requestAnimationFrame", "setInterval",
  src.slice(i, j) + "; return { restartAgent, bringBack, chatToggle, chatRead, chatLog, chatPart, chatSend, chats, chatKey };")(
  el, agentsOf, async (m, method, path, body) => { calls.push(body === undefined ? [method, path] : [method, path, body]);
    const a = typeof answer === "function" ? answer(path) : answer; if (a instanceof Error) throw a; return a; },
  (host, machine, rest) => "/hosts/" + host + (machine ? "/incus/instances/" + machine : "") + "/agents" + (rest || ""),
  (t, bad) => told.push([t, !!bad]), () => {}, async (...a) => { loads.push(a); }, page,
  { confirm: (q) => { asked.push(q); return yes; } }, () => {}, (fn, ms) => timers.push([fn, ms]));
const text = (n) => typeof n === "string" ? n : n.kids.map(text).join(" ");
const all = (n, tag) => typeof n === "string" ? [] : (n.tag === tag ? [n] : []).concat(...n.kids.map((k) => all(k, tag)));
const fail = [];
const ok = (name, cond) => { if (cond) console.log("ok   - " + name); else { console.log("FAIL - " + name); fail.push(name); } };
const x = { id: "ab12", project: "web" };
(async () => {
  // Restart: asked first; no means nothing sent
  agentsOf["h|"] = {}; agentsOf["h|m1"] = {}; yes = false;
  await lib.restartAgent("h", "", x);
  const none = calls.length;
  yes = true; answer = { return: 0, output: "restarted ab12" };
  await lib.restartAgent("h", "m1", x);
  answer = { return: 2, said: "kit restart: no session ab12 of the kit (kit list)" };
  await lib.restartAgent("h", "", x);
  ok("restart: asked first, and no sends nothing; yes restarts it through the centre, here and in a machine; a kit that says no is told; the list is read again",
    none === 0 && asked.length === 3 && asked[0].startsWith("Restart the agent ab12 of web on h?") && asked[0].includes("a tool call at work is ended")
    && JSON.stringify(calls) === JSON.stringify([["POST", "/hosts/h/incus/instances/m1/agents/ab12/restart"], ["POST", "/hosts/h/agents/ab12/restart"]])
    && JSON.stringify(told) === JSON.stringify([["The agent ab12 on m1 is started anew.", false], ["The kit on h did not restart it: kit restart: no session ab12 of the kit (kit list)", true]])
    && loads.length === 2 && !agentsOf["h|"].busy);
  // Bring back (past-sessions): asked first; kit restart ID runs there through the centre's restart
  calls.length = 0; told.length = 0; asked.length = 0; loads.length = 0; yes = false;
  await lib.bringBack("h", "m1", { id: "cd34", project: "web" });
  const backNone = calls.length;
  yes = true; answer = { return: 0, output: "brought back cd34" };
  await lib.bringBack("h", "m1", { id: "cd34", project: "web" });
  answer = { return: 1, said: "kit restart: the conversation of cd34 is gone" };
  await lib.bringBack("h", "", { id: "cd34", project: "web" });
  ok("bring back: asked first, and no sends nothing; yes runs kit restart ID on the machine through the centre; a kit that says no is told; the list is read again",
    backNone === 0 && asked.length === 3 && asked[1].startsWith("Bring back the agent cd34 of web on m1?") && asked[1].includes("its own conversation")
    && JSON.stringify(calls) === JSON.stringify([["POST", "/hosts/h/incus/instances/m1/agents/cd34/restart"], ["POST", "/hosts/h/agents/cd34/restart"]])
    && JSON.stringify(told) === JSON.stringify([["The agent cd34 on m1 is brought back.", false], ["The kit on h did not bring it back: kit restart: the conversation of cd34 is gone", true]])
    && loads.length === 2 && !agentsOf["h|"].busy);
  // Chat: opened, read from the start, then from the byte the kit gave; the conversation's name goes into the path as it is
  calls.length = 0; told.length = 0;
  const cid = "5ecec735-0000-4000-8000-000000000001", k = lib.chatKey("h", "", "ab12");
  const first = [{ at: 0, who: "you", text: "read the file", tools: [], pictures: 1, cut: false, time: "2026-12-06T13:33:11.139Z" },
    { at: 90, who: "agent", text: "", tools: ["Read: /etc/hostname"], pictures: 0, cut: false },
    { at: 200, who: "agent", text: "It says box.", tools: [], pictures: 0, cut: true }];
  answer = { return: 0, session: "ab12", conversation: cid, state: "idle", next: 300, more: 4, messages: first };
  lib.chatToggle("h", "", x);
  await new Promise((r) => setImmediate(r));
  answer = { return: 0, session: "ab12", conversation: cid, state: "busy", next: 420, more: 0, messages: [{ at: 300, who: "you", text: "go on", tools: [], pictures: 0, cut: false }] };
  await lib.chatRead(k);
  const c = lib.chats[k];
  ok("chat: the first read takes the conversation from its start; the next from the conversation and the byte the kit gave, in the path as they are",
    JSON.stringify(calls) === JSON.stringify([["GET", "/hosts/h/agents/ab12/chat"], ["GET", "/hosts/h/agents/ab12/chat/" + cid + ":300"]])
    && c.messages.length === 4 && c.next === 420 && c.state === "busy" && c.more === 4);
  const log = lib.chatLog(k), blocks = all(log, "div").filter((n) => /^msg /.test(n.props.cls));
  ok("chat: the owner's messages and the agent's apart, the agent's text and tool calls one after another in one block; a tool call a line; a picture a word; a cut text marked; the messages left out counted",
    blocks.map((b) => b.props.cls).join() === "msg you,msg agent,msg you"
    && text(blocks[0]).includes("you 13:33") && text(blocks[0]).includes("read the file") && text(blocks[0]).includes("a picture, not shown")
    && JSON.stringify(all(blocks[1], "p").map((n) => [n.props.cls || "", text(n)])) === JSON.stringify([["tool", "Read: /etc/hostname"], ["", "It says box. [cut]"]])
    && text(log).includes("4 earlier messages are not shown") && log.props.role === "log");
  // another conversation (a /clear): what was shown goes
  answer = { return: 0, conversation: "77777777-0000", state: "idle", next: 50, more: 0, messages: [{ at: 0, who: "you", text: "/clear", tools: [], pictures: 0, cut: false }] };
  await lib.chatRead(k);
  const cleared = c.messages.map((m) => m.text).join();
  answer = { return: 0, conversation: "77777777-0000", state: "idle", next: 60, more: 0, messages: [{ at: 0, who: "you", text: "/clear", tools: [], pictures: 0, cut: false }] };
  await lib.chatRead(k);
  answer = { return: 1, said: "kit chat: no session ab12 of the kit (kit list)" };
  await lib.chatRead(k);
  const refused = c.error;
  answer = new Error("the host does not answer");
  await lib.chatRead(k);
  ok("chat: another conversation, or the file read from its start again, shows what the kit gave only; a kit that says no and a host that does not answer are said in the chat, and what was shown stays",
    cleared === "/clear" && c.messages.map((m) => m.text).join() === "/clear" && refused === "The kit on h did not read the conversation: kit chat: no session ab12 of the kit (kit list)"
    && c.error === "the host does not answer" && text(lib.chatLog(k)).includes("the host does not answer"));
  // more came since the last read than the kit prints at once: the gap is said where it was
  const idle = { return: 0, conversation: "77777777-0000", state: "idle", next: 60, more: 0, messages: [] };
  answer = Object.assign({}, idle, { next: 900, more: 250, messages: [{ at: 800, who: "agent", text: "the newest", tools: [], pictures: 0, cut: false }] });
  await lib.chatRead(k);
  ok("chat: messages that came since the last read and are not given are said where they came",
    text(lib.chatLog(k)).includes("250 messages came here that are not shown") && c.messages.slice(-2)[0].gap === 250 && c.next === 900);
  // Send: the text as typed; the box emptied only when it holds what was sent; a session not idle keeps it
  calls.length = 0;
  const sentText = "two lines;\n$(touch x) \"q\"", box = { value: sentText };
  const now = { value: sentText, dataset: { fid: "chat-text:" + k, dirty: "1" } }, other = { value: "more typed", dataset: { fid: "chat-text:" + k, dirty: "1" } };
  Object.assign(idle, { next: 900 });
  fidNodes.push(now);
  answer = (path) => path.endsWith("/say") ? { return: 0, output: "sent to ab12\n" } : idle;
  await lib.chatSend(k, box);
  const sent = c.said, emptied = now.value === "" && !now.dataset.dirty;
  fidNodes.length = 0; fidNodes.push(other);
  await lib.chatSend(k, box);
  const kept = other.value === "more typed" && other.dataset.dirty === "1";
  fidNodes.length = 0;
  answer = (path) => path.endsWith("/say") ? { return: 75, said: "kit say: ab12 is not idle" } : idle;
  await lib.chatSend(k, box);
  const busy = c.said;
  answer = (path) => path.endsWith("/say") ? new Error("400: the message: from 1 to 40000 bytes") : idle;
  await lib.chatSend(k, box);
  const no = c.said;
  await lib.chatSend(k, { value: " \n " });
  ok("chat: Send gives the text as typed to the centre's say, and reads the chat again; the box is emptied only when it holds what was sent; a session not idle is said so and the text is kept; a refusal is told; an empty text is not sent",
    JSON.stringify(calls.slice(0, 2)) === JSON.stringify([["POST", "/hosts/h/agents/ab12/say", { text: sentText }], ["GET", "/hosts/h/agents/ab12/chat/77777777-0000:900"]])
    && calls.length === 8 && sent.text === "Sent." && !sent.bad && emptied && kept && busy.bad && busy.text.includes("not idle") && busy.text.includes("The text is kept here")
    && no.bad && no.text === "Not sent: 400: the message: from 1 to 40000 bytes" && !c.sending);
  answer = Object.assign({}, idle, { state: "busy" });
  await lib.chatRead(k);
  ok("chat: what a send got is said until the session's state changes", c.said === "" && c.state === "busy");
  const part = lib.chatPart(k), f = all(part, "form")[0], area = all(f, "textarea")[0];
  ok("chat: the box of a message says where it goes and keeps its text over a repaint (its data-fid); the state is said beside Send; a / and a ! first are told",
    area.props["aria-label"] === "A message to the agent ab12" && area.props["data-fid"] === "chat-text:" + k && text(f).includes("The agent is at work")
    && all(f, "button")[0].props.type === "submit" && text(part).includes("a text that begins with / is a command of Claude Code") && text(part).includes("begins with ! is not sent"));
  // the timer: every 3 seconds, the open chats on the screen only, the page seen; less often after a failure
  ok("chat: the open chats are read every 3 seconds", timers.length === 1 && timers[0][1] === 3000);
  const tick = () => new Promise((r) => setImmediate(r));
  calls.length = 0; answer = idle;
  timers[0][0](); await tick();
  const unseen = calls.length;
  onScreen.push(k);
  timers[0][0](); await tick();
  const seen = calls.length;
  answer = new Error("the host does not answer");
  timers[0][0](); await tick();
  const waits = c.again - Date.now();
  timers[0][0](); await tick();
  const backed = calls.length;
  c.again = 0; answer = idle;
  timers[0][0](); await tick();
  const back = calls.length, healed = c.failed === 0 && c.error === "";
  lib.chatToggle("h", "", x); const gone = !lib.chats[k];
  timers[0][0](); await tick();
  ok("chat: the timer reads an open chat that is on the screen only; after a failure it waits longer and asks again when the wait is over; Chat again closes it and nothing is read of it",
    unseen === 0 && seen === 1 && waits > 5000 && waits <= 6000 && backed === 2 && back === 3 && healed && gone && calls.length === 3);
  process.exitCode = fail.length ? 1 : 0;
})();
JS
  node "$T/chat.js" "$S" > "$T/chat.out" 2>&1
  rc=$?
  cat "$T/chat.out"
  check "chat: a session's chat and Restart, built on fake elements" $rc
else
  echo "ok - skipped: no node"
fi

echo "passed $PASS, failed $FAIL"
[ "$FAIL" = 0 ]
