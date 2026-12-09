#!/usr/bin/env bash
# tests/centre.test.sh - the control centre's server end to end: two real dashboards (dashboard/dash.py) on free
# ports of 127.0.0.1, each with its own temp HOME and tmux on its own socket; a fake old dashboard (api 0);
# a second centre; the centre on a free port; a fake tailscale on PATH that prints the peers. HOME is a temp folder.
# Exit 0 when every case passes.
REPO=$(cd "$(dirname "$0")/.." && pwd -P)
T=$(mktemp -d) || exit 1; T=$(cd "$T" && pwd -P)
SOCK="centretest-$$-$RANDOM"
PIDS=""
cleanup() { for p in $PIDS; do kill "$p" 2>/dev/null; done; env -u TMUX tmux -L "$SOCK" kill-server 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
export HOME="$T/home"; BIN="$T/bin"; mkdir -p "$HOME" "$BIN" "$T/work" "$T/home1" "$T/home2" "$T/home3" || exit 1
freeport() { python3 -I -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
P1=$(freeport); P2=$(freeport); OLD=$(freeport); C=$(freeport); D=$(freeport); DEAD=$(freeport)
B="http://127.0.0.1:$C"
PASS=0; FAIL=0; RC=0; OUT=""
check() { if [ "$2" = 0 ]; then PASS=$((PASS+1)); echo "ok   - $1"; else FAIL=$((FAIL+1)); echo "FAIL - $1"; fi; }
# req METHOD PATH [BODY]: sets RC (HTTP status) and OUT (answer body) for the centre
req() {
  local data=()
  [ -n "${3:-}" ] && data=(-H 'Content-Type: application/json' --data-binary "$3")
  RC=$(curl -s -o "$T/body" -w '%{http_code}' -X "$1" "${data[@]}" "$B$2"); OUT=$(cat "$T/body")
}
# jq_ EXPR: evaluates EXPR on the last answer body (variable d) and prints it
jq_() { python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1]))' "$1" < "$T/body" 2>/dev/null; }

# the fake network: this machine and one peer on 127.0.0.1, one peer offline
cat > "$T/status.json" <<'JSON'
{"Self":{"HostName":"this-box","TailscaleIPs":["127.0.0.1"],"Online":true,"UserID":1},
 "User":{"1":{"LoginName":"owner@example.com"}},
 "Peer":{"nodeA":{"HostName":"peer-a","TailscaleIPs":["127.0.0.1"],"Online":true,"UserID":1},
         "nodeB":{"HostName":"peer-off","TailscaleIPs":["192.0.2.7"],"Online":false,"UserID":1}}}
JSON
printf '#!/bin/sh\n[ "$1 $2" = "status --json" ] && cat "%s/status.json" && exit 0\nexit 1\n' "$T" > "$BIN/tailscale"
chmod +x "$BIN/tailscale"

# a fake old dashboard: api 0; it logs the Authorization header of each request
cat > "$T/old.py" <<'PY'
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open(sys.argv[2], "a") as f:
            f.write("%s\n" % self.headers.get("Authorization"))
        if self.path.endswith("/hello"):
            obj = {"kind": "dashboard", "machine": "old-box", "version": "0.1", "api": 0}
        else:
            obj = {"machine": "old-box", "agents": [], "tmux": []}
        raw = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def log_message(self, *a):
        return
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
PY
python3 -I -B "$T/old.py" "$OLD" "$T/old-auth.log" > "$T/old.log" 2>&1 &
PIDS="$PIDS $!"

# two real dashboards, each with its own HOME, tmux on the isolated socket
for pair in "$T/home1:$P1" "$T/home2:$P2"; do
  env HOME="${pair%%:*}" AGENT_KIT_TMUX="tmux -L $SOCK" PATH="$BIN:$PATH" \
    python3 -I -B "$REPO/dashboard/dash.py" --port "${pair##*:}" > "$T/dash${pair##*:}.log" 2>&1 &
  PIDS="$PIDS $!"
done

# a fake gh (CENTRE_GH): keeps the repository's centre.json in $T/ghstore; a file "fail" there makes every call fail
mkdir -p "$T/ghstore"
# a fake ssh and a fake ssh-keygen (CENTRE_SSH, CENTRE_SSH_KEYGEN): the ssh logs each call as a JSON line with
# whether SSH_ASKPASS was used; the step named in FAKE_SSH_DIR/fail fails; a password is checked against FAKE_SSH_EXPECT
mkdir -p "$T/fake" "$T/tmp" && printf 'Welcome\nKEYFAKE-0123456789abc\n' > "$T/fake/api-key-output"
cat > "$T/fake/ssh" <<'PY'
#!/usr/bin/env python3
import json, os, subprocess, sys, time
d = os.environ["FAKE_SSH_DIR"]
argv = sys.argv[1:]
asks = "PubkeyAuthentication=no" in argv
with open(os.path.join(d, "ssh.log"), "a") as f:
    f.write(json.dumps({"argv": argv, "askpass": asks}) + "\n")
if asks:
    got = subprocess.run([os.environ["SSH_ASKPASS"]], capture_output=True, text=True).stdout
    if os.environ.get("SSH_ASKPASS_REQUIRE") != "force" or got != open(os.environ["FAKE_SSH_EXPECT"], encoding="utf-8").read():
        sys.stderr.write("Permission denied (password).\n")
        sys.exit(255)
remote = argv[-1]
fail = open(os.path.join(d, "fail")).read().strip() if os.path.exists(os.path.join(d, "fail")) else ""
if "authorized_keys" in remote:
    step = "auth"
elif "install.sh" in remote:
    step = "install"
elif "dash.py key" in remote:
    step = "key"
elif remote == "sh" or remote.startswith("dd of="):
    # a host the centre reaches itself (reach.py): the "machine" is the folder remote/; "down" makes ssh itself fail,
    # with the words in that file when it has some
    if os.path.exists(os.path.join(d, "down")):
        sys.stderr.write(open(os.path.join(d, "down")).read() or "Warning: noise\nagent@host: Permission denied (publickey).\n")
        sys.exit(255)
    home = os.path.join(d, "remote")
    os.makedirs(home, exist_ok=True)
    data = sys.stdin.buffer.read()
    if remote == "sh" and b"kit setup" in data and os.path.exists(os.path.join(d, "no-setup")):
        while os.path.exists(os.path.join(d, "hold")):
            time.sleep(0.05)
        sys.stdout.write("the fake ran no set-up\n")   # the centre's real copy is never set up in a test
        sys.exit(0)
    sys.exit(subprocess.run(remote.split(" "), input=data, cwd=home, env=dict(os.environ, HOME=home)).returncode)
elif remote == "bash -s" and os.path.exists(os.path.join(d, "survey")):
    sys.stdout.write(open(os.path.join(d, "survey")).read())
    sys.exit(0)
else:
    sys.stderr.write("the fake does not know this command\n")
    sys.exit(1)
if fail == step:
    sys.stderr.write("Warning: a noisy line\nboom: %s failed\n" % step)
    sys.exit(1)
if step == "key":
    sys.stdout.write(open(os.path.join(d, "api-key-output")).read())
sys.exit(0)
PY
cat > "$T/fake/ssh-keygen" <<'PY'
#!/usr/bin/env python3
import os, secrets, sys
d = os.environ["FAKE_SSH_DIR"]
open(os.path.join(d, "keygen.log"), "a").write(" ".join(sys.argv[1:]) + "\n")
f = sys.argv[sys.argv.index("-f") + 1]
if os.path.exists(f):
    sys.stderr.write("the key exists\n")
    sys.exit(1)
open(f, "w").write("-----BEGIN FAKE KEY-----\nPRIVFAKE-%s\n" % secrets.token_hex(8))
open(f + ".pub", "w").write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFAKEKEYFAKE agent-kit-centre\n")
PY
chmod +x "$T/fake/ssh" "$T/fake/ssh-keygen"
cat > "$T/gh" <<'PY'
#!/usr/bin/env python3
# fake gh for the centre's tests: "gh api PATH" (GET) and "gh api -X PUT PATH --input -" (PUT) of one file
import base64, hashlib, json, os, sys
d = os.environ["FAKE_GH_DIR"]
f = os.path.join(d, "centre.json")
def die(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(1)
if os.path.exists(os.path.join(d, "fail")):
    die("gh: could not reach GitHub")
args = sys.argv[1:]
if args[:1] != ["api"]:
    die("gh: unknown command")
args = args[1:]
if args[:2] == ["-X", "PUT"]:
    body = json.loads(sys.stdin.read())
    cur = open(f, encoding="utf-8").read() if os.path.exists(f) else None
    if cur is not None and body.get("sha") != hashlib.sha1(cur.encode("utf-8")).hexdigest():
        die("gh: sha does not match (HTTP 409)")
    with open(f, "w", encoding="utf-8") as o:
        o.write(base64.b64decode(body["content"]).decode("utf-8"))
    print(json.dumps({"content": {"path": "centre.json"}}))
else:
    if not args[0].endswith("/contents/centre.json") or not os.path.exists(f):
        die("gh: Not Found (HTTP 404)")
    text = open(f, encoding="utf-8").read()
    print(json.dumps({"sha": hashlib.sha1(text.encode("utf-8")).hexdigest(),
                      "content": base64.encodebytes(text.encode("utf-8")).decode("ascii")}))
PY
chmod +x "$T/gh"

# the centre, and a second centre on another port with its own HOME
env AGENT_KIT_FIND_PORTS="$P1,$P2,$OLD" AGENT_KIT_FIND_CENTRE_PORTS="$C,$D" PATH="$BIN:$PATH" \
  CENTRE_GH="$T/gh" FAKE_GH_DIR="$T/ghstore" CENTRE_SSH="$T/fake/ssh" CENTRE_SSH_KEYGEN="$T/fake/ssh-keygen" \
  FAKE_SSH_DIR="$T/fake" FAKE_SSH_EXPECT="$T/expect" TMPDIR="$T/tmp" python3 -I -B "$REPO/centre/centre.py" --port "$C" > "$T/centre.log" 2>&1 &
PIDS="$PIDS $!"
env HOME="$T/home3" AGENT_KIT_FIND_PORTS="$P1,$P2,$OLD" AGENT_KIT_FIND_CENTRE_PORTS="$C,$D" PATH="$BIN:$PATH" \
  python3 -I -B "$REPO/centre/centre.py" --port "$D" > "$T/centre2.log" 2>&1 &
PIDS="$PIDS $!"
for port in "$P1" "$P2" "$OLD" "$C" "$D"; do
  for _ in $(seq 50); do curl -s -o /dev/null "http://127.0.0.1:$port/" 2>/dev/null && break; sleep 0.1; done
done

# 1. hello with no key; the page says Control centre, with the CSP header, no Access-Control-Allow-Origin
req GET /api/v1/hello
[ "$RC" = 200 ] && [ "$(jq_ 'd["kind"]')" = centre ] && [ "$(jq_ 'd["api"]')" = 1 ] && [ -n "$(jq_ 'd["machine"]')" ]
check "hello: 200, kind centre, api 1, no key" $?
hdr=$(curl -s -D - -o "$T/page" "$B/")
grep -q 'Control centre' "$T/page" && printf '%s' "$hdr" | grep -qi '^Content-Security-Policy:' \
  && ! printf '%s' "$hdr" | grep -qi 'Access-Control-Allow-Origin'
check "page: says Control centre, CSP set, no Access-Control-Allow-Origin" $?

# 2. before anything is added: the two dashboards and the old one are found; this centre is not
req GET /api/v1/state
[ "$RC" = 200 ] && [ "$(jq_ "len(d['found'])")" = 3 ] && [ "$(jq_ "d['machines']")" = "[]" ] \
  && [ "$(jq_ "len([a for a in d['found'] if a['address'] in ('http://127.0.0.1:$P1','http://127.0.0.1:$P2','http://127.0.0.1:$OLD')])")" = 3 ] \
  && [ "$(jq_ "len([a for a in d['found'] if a['address']=='$B'])")" = 0 ]
check "state: the dashboards found, not added; this centre not counted" $?

# 3. add: alpha, beta, old and a machine that is down
req POST /api/v1/machines "{\"name\":\"alpha\",\"address\":\"http://127.0.0.1:$P1\"}"; a=$RC
req POST /api/v1/machines "{\"name\":\"beta\",\"address\":\"http://127.0.0.1:$P2\"}"; b=$RC
req POST /api/v1/machines "{\"name\":\"old\",\"address\":\"http://127.0.0.1:$OLD\"}"; c=$RC
req POST /api/v1/machines "{\"name\":\"down\",\"address\":\"http://127.0.0.1:$DEAD\"}"; e=$RC
[ "$a$b$c$e" = 201201201201 ]
check "machines added: 201 each" $?
req POST /api/v1/machines "{\"name\":\"alpha\",\"address\":\"http://127.0.0.1:$P1\"}"; a=$RC
req POST /api/v1/machines '{"name":"x","address":"ftp://127.0.0.1:1"}'; b=$RC
req POST /api/v1/machines 'not json'; c=$RC
[ "$a$b$c" = 400400400 ]
check "add: a name twice, a wrong address, not JSON: 400" $?

# 4. listed; each machine with its dashboard's state; the down one with an error; the old one older
req GET /api/v1/state
[ "$RC" = 200 ] && [ "$(jq_ "[m['name'] for m in d['machines']]")" = "['alpha', 'beta', 'old', 'down']" ] \
  && [ "$(jq_ "len(d['found'])")" = 0 ] \
  && [ "$(jq_ "d['machines'][0]['state'] is not None")" = True ] \
  && [ "$(jq_ "d['machines'][1]['state'] is not None")" = True ] \
  && [ "$(jq_ "d['machines'][2]['state'] is not None")" = True ] \
  && [ "$(jq_ "d['machines'][3]['error'] is not None")" = True ] \
  && [ "$(jq_ "d['machines'][0]['error']")" = None ]
check "state: machines listed; the down one shows error, the others still show" $?
[ "$(jq_ "d['machines'][2]['older']")" = True ] && [ "$(jq_ "d['machines'][0]['older']")" = False ] \
  && [ "$(jq_ "d['machines'][2]['version']")" = 0.1 ] && [ "$(jq_ "d['machines'][2]['api']")" = 0 ]
check "older: true for the dashboard that answers api 0, false for the others" $?

# 5. a project in the kit's config of each machine; the pass-through reads each, and the state shows both
for pair in "home1:work" "home2:other"; do
  mkdir -p "$T/${pair%%:*}/.config/agent-kit"
  printf '{"version": 2, "projects": {"%s": {"folder": "%s"}}}\n' "${pair##*:}" "$T/work" > "$T/${pair%%:*}/.config/agent-kit/config.json"
done
req GET "/api/v1/machines/alpha/api/v1/state"; a=$RC; A=$(jq_ "d['agents'][0]['id']")
req GET "/api/v1/machines/beta/api/v1/state"; b=$RC
[ "$a$b" = 200200 ] && [ "$A" = work ] && [ "$(jq_ "d['agents'][0]['id']")" = other ]
check "pass-through: the state of alpha and of beta, each with its project" $?
req GET /api/v1/state
[ "$(jq_ "[a['name'] for a in d['machines'][0]['state']['agents']]")" = "['work']" ] \
  && [ "$(jq_ "[a['name'] for a in d['machines'][1]['state']['agents']]")" = "['other']" ]
check "state: the agents of both machines" $?

# 6. the pass-through refuses a path outside /api/v1, an unknown machine, and a path with ..
req GET "/api/v1/machines/alpha/etc/passwd"; a=$RC
req GET "/api/v1/machines/nobody/api/v1/state"; b=$RC
c=$(curl -s --path-as-is -o /dev/null -w '%{http_code}' "$B/api/v1/machines/alpha/api/v1/../hello")
[ "$a$b" = 404404 ] && [ "$c" = 400 ]
check "pass-through: outside /api/v1 and unknown machine: 404; .. : 400" $?

# 7. a key: kept in keys.json (600), folder 700, sent as Bearer to that machine, in no answer
KEYV="k-test-0123456789abcdefSECRET"
req PUT /api/v1/machines/old "{\"key\":\"$KEYV\"}"; a=$RC; leak=0
grep -q "$KEYV" "$T/body" && leak=1
for p in /api/v1/hello /api/v1/state /api/v1/groups; do req GET "$p"; grep -q "$KEYV" "$T/body" && leak=1; done
[ "$a" = 200 ] && [ "$leak" = 0 ] && [ "$(stat -c %a "$HOME/.config/agent-kit/centre/keys.json")" = 600 ] \
  && [ "$(stat -c %a "$HOME/.config/agent-kit/centre")" = 700 ] && grep -q "$KEYV" "$HOME/.config/agent-kit/centre/keys.json"
check "key: in keys.json, mode 600, folder 700, in no API answer" $?
req GET /api/v1/state
[ "$RC" = 200 ] && [ "$(jq_ "d['machines'][2]['has_key']")" = True ] && grep -q "^Bearer $KEYV\$" "$T/old-auth.log"
check "key: sent to the machine as Bearer, and the state says has_key" $?

# 8. a machine turned off is not asked (no error); then removed
req PUT /api/v1/machines/down '{"on":false}'; a=$RC
req GET /api/v1/state
[ "$a" = 200 ] && [ "$(jq_ "d['machines'][3]['on']")" = False ] && [ "$(jq_ "d['machines'][3]['error']")" = None ] \
  && [ "$(jq_ "d['machines'][0]['state'] is not None")" = True ]
check "turned off: not asked, no error; the others still show" $?
req DELETE /api/v1/machines/down; a=$RC
req DELETE /api/v1/machines/down; b=$RC
req GET /api/v1/state
[ "$a$b" = 200404 ] && [ "$(jq_ "[m['name'] for m in d['machines']]")" = "['alpha', 'beta', 'old']" ]
check "removed: 200, then 404, and gone from the state" $?

# 9. groups saved and read back; a bad group is refused
req PUT /api/v1/groups '{"groups":[{"name":"team one","agents":["alpha/abcd","beta/wxyz"]}]}'; a=$RC
req GET /api/v1/groups
[ "$a" = 200 ] && [ "$(jq_ "d['groups'][0]['agents']")" = "['alpha/abcd', 'beta/wxyz']" ]
check "groups: saved and read back" $?
req PUT /api/v1/groups '{"groups":[{"name":"x","agents":["bad"]}]}'; a=$RC
req PUT /api/v1/groups '{"groups":"no"}'; b=$RC
[ "$a$b" = 400400 ]
check "groups: a bad agent name and a bad list: 400" $?

# 9b. settings: the two link addresses, saved and read back in the state; a bad one or an unknown key is refused
req GET /api/v1/settings; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d")" = "{'grafana': '', 'langfuse': '', 'repo': '', 'owner_key': '', 'install_cmd': '', 'ssh_key': '', 'ssh_user': ''}" ]
check "settings: empty at first, 200" $?
req PUT /api/v1/settings '{"grafana":"https://logs.example.net/","langfuse":" http://127.0.0.1:3000 "}'; a=$RC
req GET /api/v1/state; b=$RC
[ "$a$b" = 200200 ] && [ "$(jq_ "d['settings']")" = "{'grafana': 'https://logs.example.net', 'langfuse': 'http://127.0.0.1:3000', 'repo': '', 'owner_key': '', 'install_cmd': '', 'ssh_key': '', 'ssh_user': ''}" ]
check "settings: saved, trailing slash and spaces cleaned, in the state" $?
req PUT /api/v1/settings '{"grafana":"javascript:alert(1)"}'; a=$RC
req PUT /api/v1/settings '{"grafana":"https://u:p@h.example.net"}'; b=$RC
req PUT /api/v1/settings '{"logs":"https://h.example.net"}'; c=$RC
req PUT /api/v1/settings '{"grafana":"https://h.example.net?q=1"}'; e=$RC
req PUT /api/v1/settings '[1]'; f=$RC
[ "$a$b$c$e$f" = 400400400400400 ]
check "settings: a non-link, a link with a user or query, an unknown key, not an object: 400" $?
req GET /api/v1/settings
[ "$(jq_ "d['grafana']")" = "https://logs.example.net" ]
check "settings: a refused save leaves the saved ones" $?
req PUT /api/v1/settings '{"grafana":"","langfuse":""}'; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d")" = "{'grafana': '', 'langfuse': '', 'repo': '', 'owner_key': '', 'install_cmd': '', 'ssh_key': '', 'ssh_user': ''}" ]
check "settings: an empty address clears the link" $?

# 10. a foreign Origin is refused; this centre's own origin is taken
a=$(curl -s -o /dev/null -w '%{http_code}' -H 'Origin: http://evil.example' "$B/api/v1/state")
b=$(curl -s -o /dev/null -w '%{http_code}' -H "Origin: $B" "$B/api/v1/state")
[ "$a" = 403 ] && [ "$b" = 200 ]
check "origin: a foreign origin 403, the centre's own 200" $?

# 11. the second centre is reported in other_centres, and this one in the second's
req GET /api/v1/state
[ "$(jq_ "[c['address'] for c in d['other_centres']]")" = "['http://127.0.0.1:$D']" ]
check "other centres: the second centre is reported" $?
s2=$(curl -s "http://127.0.0.1:$D/api/v1/state")
printf '%s' "$s2" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if [c["address"] for c in d["other_centres"]]==["http://127.0.0.1:'"$C"'"] else 1)'
check "other centres: this centre is reported by the second" $?
# the other centre's machine name is in its entry (the page prints it): a name, not missing
printf '%s' "$s2" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if all(isinstance(c.get("machine"), str) and c["machine"] for c in d["other_centres"]) else 1)'
check "other centres: each entry names its machine" $?
[ "$(python3 -I -c '
import sys; sys.path.insert(0, sys.argv[1]); import find
asked = []
find.ask = lambda addr, port: asked.append((addr, port)) or {"kind": "centre"}
st = {"Self": {"HostName": "me", "TailscaleIPs": ["100.64.0.1"], "Online": True},
      "Peer": {"p": {"HostName": "peer", "TailscaleIPs": ["100.64.0.2"], "Online": True}}}
got = find.scan(st, 8766, [8765, 8766])
print(sorted(asked) == [("100.64.0.1", 8765), ("100.64.0.2", 8765), ("100.64.0.2", 8766)]
      and [c["address"] for c in got["centres"]] == ["http://100.64.0.1:8765", "http://100.64.0.2:8765", "http://100.64.0.2:8766"])
' "$REPO/centre")" = True ]
check "discovery: the centre does not ask its own port on its own addresses; the other ports and machines are asked" $?

# 12. a body over 1 MB: 413; a machine that is not there: 404
head -c 1200000 /dev/zero | tr '\0' 'a' > "$T/big"
a=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' --data-binary "@$T/big" "$B/api/v1/machines")
req PUT /api/v1/machines/nope '{"on":true}'; b=$RC
[ "$a$b" = 413404 ]
check "body over 1 MB: 413; unknown machine: 404" $?

# 13. the repository: the repo field is checked and kept; export has no key; save, then load on an empty centre
#     (machines off, no keys) and on this one (keys kept); a wrong file changes nothing; gh failing; no repo: 400
req PUT /api/v1/settings '{"grafana":"","langfuse":"","repo":"owner/name"}'; a=$RC
req GET /api/v1/settings
[ "$a" = 200 ] && [ "$(jq_ "d['repo']")" = "owner/name" ]
check "repo: set with PUT and read back" $?
codes=""
for r in "-x/y" "a" "a/b/c" ".x/y" "a/" "a b/c"; do req PUT /api/v1/settings "{\"repo\":\"$r\"}"; codes="$codes$RC"; done
req GET /api/v1/settings
[ "$codes" = 400400400400400400 ] && [ "$(jq_ "d['repo']")" = "owner/name" ]
check "repo: a leading dash or dot, one part, three parts, a space: 400; the saved one stays" $?
req PUT /api/v1/settings '{"grafana":"","langfuse":"","repo":""}'; a=$RC
req POST /api/v1/repo/save; b=$RC
req POST /api/v1/repo/load; c=$RC
[ "$a$b$c" = 200400400 ] && [ ! -e "$T/ghstore/centre.json" ]
check "no repo set: save and load give 400, nothing asked of gh" $?
req PUT /api/v1/settings '{"grafana":"","langfuse":"","repo":"owner/name"}'; a=$RC
[ "$a" = 200 ]
check "repo: set again" $?

# export and save: the file has the machines, groups and links, and no key
req POST /api/v1/repo/save; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d['ok']")" = True ] && [ -s "$T/ghstore/centre.json" ]
check "save: 200 and the file is in the repository" $?
grep -q "$KEYV" "$T/ghstore/centre.json"; [ $? = 1 ]
check "save: the machine's key is not in the file" $?
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); m=d["machines"]
ok = d["format"] == 1 and [x["name"] for x in m] == ["alpha","beta","old"] and all(set(x) == {"name","address","on","added"} for x in m) \
  and d["groups"][0]["name"] == "team one" and set(d["links"]) == {"grafana","langfuse"}
sys.exit(0 if ok else 1)' "$T/ghstore/centre.json"
check "save: the file holds the machines, the groups and the links, with the fields listed" $?

# save then load on a second, empty centre (its own HOME): the machines come in off, with no keys
E=$(freeport)
env HOME="$T/home4" CENTRE_GH="$T/gh" FAKE_GH_DIR="$T/ghstore" AGENT_KIT_FIND_PORTS="$P1,$P2,$OLD" \
  AGENT_KIT_FIND_CENTRE_PORTS="$C,$D" PATH="$BIN:$PATH" python3 -I -B "$REPO/centre/centre.py" --port "$E" > "$T/centre3.log" 2>&1 &
PIDS="$PIDS $!"
for _ in $(seq 50); do curl -s -o /dev/null "http://127.0.0.1:$E/" 2>/dev/null && break; sleep 0.1; done
MAIN=$B; B="http://127.0.0.1:$E"
req PUT /api/v1/settings '{"grafana":"","langfuse":"","repo":"owner/name"}'; a=$RC
req POST /api/v1/repo/load; b=$RC
req GET /api/v1/state
[ "$a$b" = 200200 ] && [ "$(jq_ "[m['name'] for m in d['machines']]")" = "['alpha', 'beta', 'old']" ] \
  && [ "$(jq_ "[m['on'] for m in d['machines']]")" = "[False, False, False]" ] \
  && [ "$(jq_ "[m['has_key'] for m in d['machines']]")" = "[False, False, False]" ] \
  && [ "$(jq_ "[g['name'] for g in d['groups']]")" = "['team one']" ]
check "load on an empty centre: machines and groups come in; machines off, no keys" $?
grep -rq "$KEYV" "$T/home4"; [ $? = 1 ]
check "load on an empty centre: no key anywhere in its folder" $?
B=$MAIN

# load on this centre: the machines are the same, the keys are kept
req POST /api/v1/repo/load; a=$RC
req GET /api/v1/state
[ "$a" = 200 ] && [ "$(jq_ "[m['name'] for m in d['machines']]")" = "['alpha', 'beta', 'old']" ] \
  && [ "$(jq_ "d['machines'][2]['has_key']")" = True ] && grep -q "$KEYV" "$HOME/.config/agent-kit/centre/keys.json"
check "load on this centre: the keys are kept" $?

# a wrong file changes nothing: a bad name, a wrong format, not JSON
printf '%s' '{"format":1,"machines":[{"name":"bad name!","address":"http://127.0.0.1:1","on":true,"added":"x"}],"groups":[],"links":{}}' > "$T/ghstore/centre.json"
req POST /api/v1/repo/load; a=$RC
printf '%s' '{"format":2}' > "$T/ghstore/centre.json"
req POST /api/v1/repo/load; b=$RC
printf '%s' 'not json' > "$T/ghstore/centre.json"
req POST /api/v1/repo/load; c=$RC
req GET /api/v1/state
[ "$a$b$c" = 400400502 ] && [ "$(jq_ "[m['name'] for m in d['machines']]")" = "['alpha', 'beta', 'old']" ] \
  && [ "$(jq_ "d['machines'][2]['has_key']")" = True ] && [ "$(jq_ "d['groups'][0]['name']")" = "team one" ]
check "wrong file: a bad name, a wrong format, not JSON: refused, nothing changed" $?
req POST /api/v1/repo/save; a=$RC
[ "$a" = 200 ]
check "the good file is written again" $?

# gh failing: 502 with the error text, the centre still answers
touch "$T/ghstore/fail"
req POST /api/v1/repo/save; a=$RC; ea=$(jq_ "d['error']"); oka=$(jq_ "d['ok']")
req POST /api/v1/repo/load; b=$RC
req GET /api/v1/state; c=$RC
rm -f "$T/ghstore/fail"
[ "$a$b$c" = 502502200 ] && [ "$oka" = False ] && [ -n "$ea" ]
check "gh failing: 502 with ok false, no crash, the centre answers" $?

# 16a. the survey: only a machine that lets the centre in is listed; one that does not is a line of the log
req POST /api/v1/survey; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d['machines'], d['asked'], [(x['name'], x['address'], x['error']) for x in d['log']]")" \
  = "([], 2, [('this-box', '127.0.0.1', 'the fake does not know this command'), ('peer-a', '127.0.0.1', 'the fake does not know this command')])" ] \
  && [ "$(jq_ "all(isinstance(x['time'], int) for x in d['log'])")" = True ]
check "survey: no machine lets the centre in: the list is empty and each machine is a line of the log" $?
grep -q '^survey: peer-a (127.0.0.1): the fake does not know this command$' "$T/centre.log"
check "survey: the line is in the centre's own output too" $?
printf 'user\tagent\t/home/agent\nkit\tnew\tv2.0.0\nend\n' > "$T/fake/survey"
req POST /api/v1/survey; a=$RC; rm -f "$T/fake/survey"
[ "$a" = 200 ] && [ "$(jq_ "[(m['ok'], m['sign_in'], m['users'][0]['user']) for m in d['machines']], d['asked'], len(d['log'])")" \
  = "([(True, 'root', 'agent')], 2, 2)" ]
check "survey: a machine that lets the centre in is listed; the log keeps its earlier lines" $?
req GET /api/v1/survey
[ "$RC" = 200 ] && [ "$(jq_ "len(d['machines']), len(d['log'])")" = "(1, 2)" ]
check "survey: the last answer and the log are read with no call to a machine" $?

# 17. the centre's key is made once, with its modes; no private part in any answer
LEAKS=0; SECRETS='PRIVFAKE|PW-test-7731|KEYFAKE-0'
leaks() { grep -Eq "$SECRETS" "$T/body" && LEAKS=1; }
req GET /api/v1/ssh/key; a=$RC; pub=$(jq_ 'd["public"]'); leaks
req GET /api/v1/ssh/key; b=$RC; leaks
[ "$a$b" = 200200 ] && [ "${pub%% *}" = ssh-ed25519 ] && [ "$(wc -l < "$T/fake/keygen.log")" = 1 ] && [ "$LEAKS" = 0 ] \
  && [ "$(stat -c %a "$HOME/.config/agent-kit/centre/ssh")" = 700 ] && [ "$(stat -c %a "$HOME/.config/agent-kit/centre/ssh/id_ed25519")" = 600 ]
check "ssh key: made once, folder 700, private 600, no private part in any answer" $?

# 18. plan: the steps as data, in order; the owner's key step only when a key is set; a wrong address refused
python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import ssh_add, store
p = ssh_add.plan("box.example", "agent", ssh_add.INSTALL_CMD, "ssh-ed25519 AAAA agent-kit-centre", "ssh-ed25519 BBBB me")
q = ssh_add.plan("box.example", "agent", "", "ssh-ed25519 AAAA agent-kit-centre")
ok = [s["step"] for s in p] == ["authorize centre key", "authorize owner key", "install", "read key"]
ok = ok and [s["step"] for s in q] == ["authorize centre key", "install", "read key"]
ok = ok and [s["timeout"] for s in p] == [20, 20, 900, 20] and [s["sign_in"] for s in p] == [True, True, False, False]
ok = ok and "install.sh" in ssh_add.INSTALL_CMD and "~/start.sh" in ssh_add.INSTALL_CMD and "\n" not in ssh_add.INSTALL_CMD
try:
    ssh_add.plan("-oProxyCommand=x", "agent", "", "ssh-ed25519 AAAA")
    ok = False
except store.Invalid:
    pass
sys.exit(0 if ok else 1)' "$REPO/centre"
check "plan: the steps in order, the owner's key step only when set, a wrong address refused" $?

# 19. the owner's key and the install command: checked; a good pair is kept and read back
codes=""; long=$(head -c 501 /dev/zero | tr '\0' a)
for body in '{"owner_key":"ssh-dss AAAAB3Nza"}' '{"owner_key":"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabc\nevil"}' \
  '{"owner_key":"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabc bad/comment"}' '{"install_cmd":"a\nb"}' '{"install_cmd":"a\u0000b"}' \
  "{\"install_cmd\":\"$long\"}"; do
  req PUT /api/v1/settings "$body"; codes="$codes$RC"
done
KEYOK="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdef owner@box"
req PUT /api/v1/settings "{\"grafana\":\"\",\"langfuse\":\"\",\"repo\":\"\",\"owner_key\":\"$KEYOK\",\"install_cmd\":\"\"}"; a=$RC
req GET /api/v1/settings
[ "$codes" = 400400400400400400 ] && [ "$a" = 200 ] && [ "$(jq_ "d['owner_key']")" = "$KEYOK" ] && [ "$(jq_ "d['install_cmd']")" = "" ]
check "settings: a bad owner key or install command 400 (two lines, a NUL, 501 characters); a good owner key kept" $?

# a helper: wait for a job to end; every answer on the way is checked for secrets
wait_job() {
  STATE=running
  for _ in $(seq 150); do
    req GET "/api/v1/machines/ssh/$1"; leaks; STATE=$(jq_ 'd["state"]')
    [ "$STATE" = running ] || break
    sleep 0.1
  done
}

# 20. a full run with no password: the centre's key, the owner's key, the install, the key read; the machine is added
: > "$T/fake/ssh.log"
req POST /api/v1/machines/ssh '{"name":"gamma","address":"ssh-box"}'; a=$RC; leaks; job=$(jq_ 'd["id"]')
wait_job "$job"
steps=$(jq_ "[s['step']+'='+str(s['ok']) for s in d['steps']]")
[ "$a" = 202 ] && [ "$STATE" = done ] && [ "$steps" = "['authorize centre key=True', 'authorize owner key=True', 'install=True', 'read key=True', 'add machine=True']" ] \
  && python3 -I -c 'import json,sys
c = sys.argv[1]; L = [json.loads(x) for x in open(sys.argv[2])]; a = L[0]["argv"]
m = {x["name"]: x for x in json.load(open(c + "/machines.json"))}; k = json.load(open(c + "/keys.json"))
ok = len(L) == 4 and not any(x["askpass"] for x in L) and "BatchMode=yes" in a and a[a.index("-i") + 1].endswith("/ssh/id_ed25519")
ok = ok and "agent@ssh-box" in a and a[-2] == "--" and "install.sh && chmod" in L[2]["argv"][-1]
ok = ok and m["gamma"]["address"] == "http://ssh-box:8765" and m["gamma"]["on"] is True and k["gamma"] == "KEYFAKE-0123456789abc"
sys.exit(0 if ok else 1)' "$HOME/.config/agent-kit/centre" "$T/fake/ssh.log"
check "ssh add: a full run adds the machine, on, with the key the fake printed; the steps and the commands are right" $?

# 21. a failing install: the step is named, nothing is added
printf 'install\n' > "$T/fake/fail"
req POST /api/v1/machines/ssh '{"name":"gamma2","address":"ssh-box2"}'; a=$RC; leaks; job=$(jq_ 'd["id"]')
wait_job "$job"; rm -f "$T/fake/fail"
last=$(jq_ "d['steps'][-1]['step']+'|'+str(d['steps'][-1]['ok'])+'|'+d['error']")
[ "$a" = 202 ] && [ "$STATE" = failed ] && [ "$last" = "install|False|boom: install failed" ] \
  && ! grep -q '"gamma2"' "$HOME/.config/agent-kit/centre/machines.json" && ! grep -q 'gamma2' "$HOME/.config/agent-kit/centre/keys.json"
check "ssh add: a failing install names its step, adds nothing" $?

# 22. a password: asked once, used only for the two sign-in steps through SSH_ASKPASS; not in the fake's log, not under
#     HOME, not in any answer; the temp folder is gone; the install and the rest use the key
PW='PW-test-7731-secret'; printf '%s' "$PW" > "$T/expect"
req PUT /api/v1/settings "{\"grafana\":\"\",\"langfuse\":\"\",\"repo\":\"\",\"owner_key\":\"$KEYOK\",\"install_cmd\":\"./install.sh --owner-test\"}"
: > "$T/fake/ssh.log"; LEAKS=0
req POST /api/v1/machines/ssh "{\"name\":\"delta\",\"address\":\"ssh-box3\",\"user\":\"helper\",\"password\":\"$PW\"}"; a=$RC
grep -q "$PW" "$T/body" && LEAKS=1; job=$(jq_ 'd["id"]')
wait_job "$job"
[ "$a" = 202 ] && [ "$STATE" = done ] && [ "$LEAKS" = 0 ] \
  && python3 -I -c 'import json,sys; L = [json.loads(x) for x in open(sys.argv[1])]
ok = len(L) == 4 and [x["askpass"] for x in L] == [True, True, False, False] and "helper@ssh-box3" in L[0]["argv"]
ok = ok and "PubkeyAuthentication=no" in L[0]["argv"] and "BatchMode=yes" not in L[1]["argv"] and "--owner-test" in L[2]["argv"][-1]
sys.exit(0 if ok else 1)' "$T/fake/ssh.log"
check "password: the two sign-in steps use SSH_ASKPASS; the rest use the key; the install is the one set" $?
if grep -rqs "$PW" "$HOME" "$T/fake/ssh.log" "$T/centre.log" "$T/body" "$T/tmp"; then PWLEAK=1; else PWLEAK=0; fi
[ "$PWLEAK" = 0 ] && [ -z "$(ls -A "$T/tmp")" ]
check "password: not in the fake's log, the centre's log, any file under HOME or any answer; the temp folder is gone" $?
[ "$LEAKS" = 0 ] && ! grep -rqs 'PRIVFAKE' "$T/fake/ssh.log"
check "secrets: no private key, API key or password in any SSH answer" $?

# 23. a wrong address, user or password, or a name there already: refused before any ssh runs (the fake's log stays empty)
: > "$T/fake/ssh.log"; codes=""
for body in '{"name":"omega","address":"-oProxyCommand=x"}' '{"name":"omega","address":"a b"}' '{"name":"omega","address":"a;b"}' \
  '{"name":"omega","address":"box","user":"Root"}' '{"name":"omega","address":"box","user":"1abc"}' \
  '{"name":"omega","address":"box","user":"a b"}' '{"name":"gamma","address":"box"}' '{"name":"omega","address":"box","password":"x\ny"}'; do
  req POST /api/v1/machines/ssh "$body"; codes="$codes$RC"
done
[ "$codes" = 400400400400400400400400 ] && [ ! -s "$T/fake/ssh.log" ]
check "ssh add: a wrong address, user or password, a name there already: 400, no ssh run" $?

# 24. Incus: a local TLS fake (its own certificate, pinned by the centre as server.crt) answers the Incus API. The centre's
#     client certificate and key are in its incus folder. Settings are checked; names and images are checked before any
#     request (the fake's log does not grow); the method, path, project and body reach the fake; a failure is 502; the
#     certificate and key text never reaches an answer, the centre's log or the fake's log.
INC="$T/incus"; IF="$HOME/.config/agent-kit/centre/incus/hosts/h0"
mkdir -p "$INC" "$IF" && chmod 700 "$IF" && touch "$INC/requests.log"
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$INC/server.key" -out "$INC/server.crt" -days 2 -subj /CN=127.0.0.1 \
  -addext "subjectAltName=IP:127.0.0.1" 2>/dev/null
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$IF/client.key" -out "$IF/client.crt" -days 2 -subj /CN=centre 2>/dev/null
chmod 600 "$IF/client.key"; cp "$INC/server.crt" "$IF/server.crt"
cat > "$INC/fake.py" <<'PY'
import http.server, json, os, ssl, sys
port, log, d = int(sys.argv[1]), sys.argv[2], sys.argv[3]
ANS = {
    "/1.0/instances": [{"name": "m1", "status": "Running", "type": "container", "profiles": ["default"], "state": {"network": {
        "lo": {"addresses": [{"family": "inet", "address": "127.0.0.1", "scope": "local"}]},
        "eth0": {"addresses": [{"family": "inet", "address": "192.0.2.42", "scope": "global"},
                               {"family": "inet6", "address": "fe80::1", "scope": "link"}]}}}}],
    "/1.0/profiles/default": {"name": "default", "description": "d", "config": {"cloud-init.user-data": "old", "limits.cpu": "2"},
                              "devices": {"root": {"type": "disk", "path": "/", "pool": "default"}}},
    "/1.0/profiles": [{"name": "default", "description": "d", "config": {"cloud-init.user-data": "#cloud-config\npackages: [git]"}}],
    "/1.0/images": [{"fingerprint": "abc123def4567890", "properties": {"description": "Debian 13"}, "aliases": [{"name": "debian/13"}]}],
}
class H(http.server.BaseHTTPRequestHandler):
    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8", "replace")[:2000] if n else ""
        with open(log, "a") as f:
            f.write(json.dumps({"method": self.command, "path": self.path, "body": body}) + "\n")
        path = self.path.split("?")[0]
        OP = "11111111-2222-3333-4444-555555555555"
        text = None
        if os.path.exists(os.path.join(d, "fail")):
            obj, code = {"type": "error", "error": "the fake failed", "error_code": 500}, 500
        elif self.command == "GET" and path == "/1.0/operations/%s" % OP and os.path.exists(os.path.join(d, "gone")):
            obj, code = {"type": "error", "error": "Operation not found", "error_code": 404}, 404
        elif self.command == "GET" and path == "/1.0/operations/%s" % OP:
            # an operation ends as the file op says: failed, running, else done
            how = open(os.path.join(d, "op")).read().strip() if os.path.exists(os.path.join(d, "op")) else ""
            op = {"failed": {"id": OP, "status": "Failure", "status_code": 400, "err": "no space left"},
                  "running": {"id": OP, "status": "Running", "status_code": 103, "err": "",
                              "metadata": {"download_progress": "rootfs: 41%"}}}.get(
                      how, {"id": OP, "status": "Success", "status_code": 200, "err": ""})
            if not how and os.path.exists(os.path.join(d, "exec")):   # the operation of a command run in a machine
                op["metadata"] = {"return": 0 if os.path.exists(os.path.join(d, "exec-out")) else 1,
                                  "output": {"1": "/1.0/instances/m1/logs/exec-output/exec_1.stdout", "2": "/etc/passwd"}}
            obj, code = {"type": "sync", "metadata": op}, 200
        elif self.command == "GET" and path == "/1.0/instances/m1/logs/exec-output/exec_1.stdout":
            said = os.path.join(d, "exec-out")      # what the command wrote, when the test gave it
            text, code = (open(said).read() if os.path.exists(said) else "Sign in to Claude: run claude auth login\n"), 200
        elif self.command == "GET" and path == "/1.0":
            obj, code = {"type": "sync", "metadata": {"auth": "trusted"}}, 200
        elif self.command == "POST" and path == "/1.0/instances/m1/files":
            obj, code = {"type": "sync", "metadata": {}}, 200
        elif self.command == "GET" and path in ANS:
            obj, code = {"type": "sync", "metadata": ANS[path]}, 200
        elif self.command in ("POST", "PUT"):
            obj, code = ({"type": "sync", "metadata": None}, 200) if path.startswith("/1.0/profiles") else \
                ({"type": "async", "metadata": {"id": OP, "status": "Running", "status_code": 103}}, 202)
        else:
            obj, code = {"type": "error", "error": "not found"}, 404
        raw = json.dumps(obj).encode() if text is None else text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    do_GET = do_POST = do_PUT = handle_any
    def log_message(self, *a):
        return
srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(os.path.join(d, "server.crt"), os.path.join(d, "server.key"))
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
srv.serve_forever()
PY
IP=$(freeport)
python3 -I -B "$INC/fake.py" "$IP" "$INC/requests.log" "$INC" > "$INC/fake.out" 2>&1 &
PIDS="$PIDS $!"
for _ in $(seq 50); do curl -sk -o /dev/null "https://127.0.0.1:$IP/" 2>/dev/null && break; sleep 0.1; done
nlog() { wc -l < "$INC/requests.log"; }
# the last request but the waits for an operation
last() { python3 -I -c 'import json,sys; r=[json.loads(x) for x in open(sys.argv[1]).read().splitlines()]; r=[x for x in r if "/operations/" not in x["path"]][-1]; print(r["method"], r["path"], r["body"])' "$INC/requests.log"; }
waited() { tail -1 "$INC/requests.log" | grep -q '"/1.0/operations/11111111-2222-3333-4444-555555555555?project=dash-1"'; }

H0="{\"name\":\"h0\",\"provider\":\"incus\",\"url\":\"https://127.0.0.1:$IP\",\"project\":\"dash-1\"}"
req POST /api/v1/hosts '{"name":"h0","provider":"incus","url":"http://127.0.0.1:1"}'; a=$RC
req POST /api/v1/hosts '{"name":"h0","provider":"incus","url":"https://127.0.0.1:1","project":"a b"}'; b=$RC
req POST /api/v1/hosts "$H0"; c=$RC
req PUT /api/v1/settings '{"grafana":"","langfuse":"","repo":"","owner_key":"","install_cmd":"","incus_url":"https://127.0.0.1:1"}'; e=$RC
req GET /api/v1/incus/instances; f=$RC
[ "$a$b$c$e$f" = 400400201400404 ] && cmp -s "$INC/server.crt" "$IF/server.crt"
check "incus host: http:// and a project with a space refused; the https address with project dash-1 added, its files kept; the settings take no Incus and the path with no host is 404" $?

req GET /api/v1/hosts/h0/incus; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d['files']['client.key']")" = True ] && [ "$(jq_ "d['project']")" = dash-1 ] && ! grep -q 'PRIVATE KEY\|BEGIN CERTIFICATE' "$T/body"
check "incus: the address, project and the files present; no key or certificate text in the answer" $?

n0=$(nlog)
req GET /api/v1/hosts/h0/incus/instances; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "[i['name'] for i in d['instances']]")" = "['m1']" ] && [ "$(nlog)" = "$((n0+1))" ] \
  && last | grep -q '^GET /1.0/instances?recursion=2&project=dash-1 ' && [ "$(jq_ "d['instances'][0]['addresses']")" = "['192.0.2.42']" ]
check "incus instances: 200, the machine read with its global address, GET with the project" $?

req GET /api/v1/hosts/h0/incus/profiles; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "'packages' in d['profiles'][0]['cloud_init']")" = True ]
check "incus profiles: 200, the cloud-init of the profile read" $?

req GET /api/v1/hosts/h0/incus/images; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d['images'][0]['aliases']")" = "['debian/13']" ]
check "incus images: 200, the alias and fingerprint read" $?

n0=$(nlog)
req POST /api/v1/hosts/h0/incus/instances '{"name":"w1","profile":"default","image":"abc123def4567890"}'; a=$RC
[ "$a" = 201 ] && last | grep -q '^POST /1.0/instances?project=dash-1 .*"fingerprint": "abc123def4567890"' && last | grep -q '"name": "w1"' \
  && last | grep -q '"type": "container"' && ! last | grep -q 'cloud-init:config' && waited && [ "$(jq_ "d['done']")" = True ]
check "incus create: 201, a POST with the profile, the fingerprint and start; its operation waited for" $?

req POST /api/v1/hosts/h0/incus/instances '{"name":"v1","profiles":["default","kit"],"image":"images:debian/13/cloud","type":"virtual-machine","cloud_init":"#cloud-config\npackages: [git]\n"}'; a=$RC
[ "$a" = 201 ] && last | grep -q '"type": "virtual-machine"' && last | grep -q '"profiles": \["default", "kit"\]' \
  && last | grep -q '"server": "https://images.linuxcontainers.org", "protocol": "simplestreams", "alias": "debian/13/cloud"' \
  && last | grep -q '"cloud-init.user-data": "#cloud-config' && last | grep -q '"source": "cloud-init:config"'
check "incus create: a virtual machine of two profiles from the public images, with its own cloud-init" $?

echo failed > "$INC/op"; req POST /api/v1/hosts/h0/incus/instances '{"name":"w2","profile":"default","image":"abc123def4567890"}'; a=$RC
[ "$a" = 502 ] && [ "$(jq_ "d['error']")" = "no space left" ]; x=$?
echo running > "$INC/op"; req POST /api/v1/hosts/h0/incus/instances '{"name":"w3","profile":"default","image":"abc123def4567890"}'; b=$RC
[ "$x" = 0 ] && [ "$b" = 201 ] && [ "$(jq_ "(d['done'], d['operation'], d['progress'])")" = "(False, '11111111-2222-3333-4444-555555555555', 'rootfs: 41%')" ]; x=$?
rm "$INC/op"; req GET /api/v1/hosts/h0/incus/operations/11111111-2222-3333-4444-555555555555; c=$RC
touch "$INC/gone"; req GET /api/v1/hosts/h0/incus/operations/11111111-2222-3333-4444-555555555555; g=$RC; rm "$INC/gone"
[ "$x" = 0 ] && [ "$g" = 200 ] && [ "$(jq_ "(d['done'], d['over'])")" = "(True, True)" ]; x=$?
n0=$(nlog); req GET /api/v1/hosts/h0/incus/operations/..%2Fx; e=$RC
[ "$x" = 0 ] && [ "$c$e" = 200400 ] && [ "$(nlog)" = "$n0" ]
check "incus operations: a failed one is 502 with its text, a running one is asked again by its ID, one Incus no longer has is over, a wrong ID is 400" $?

req PUT /api/v1/hosts/h0/incus/profiles/default '{"description":"the kit","cloud_init":"#cloud-config\nruncmd: [true]\n"}'; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d['made']")" = False ] && last | grep -q '^PUT /1.0/profiles/default?project=dash-1 ' \
  && last | grep -q '"limits.cpu": "2"' && last | grep -q '"pool": "default"' && last | grep -q 'runcmd' && ! last | grep -q '"old"'
x=$?
req PUT /api/v1/hosts/h0/incus/profiles/kit '{"description":"","cloud_init":"#cloud-config\npackages: [git]\n"}'; b=$RC
[ "$x" = 0 ] && [ "$b" = 200 ] && [ "$(jq_ "d['made']")" = True ] && last | grep -q '^POST /1.0/profiles?project=dash-1 .*"name": "kit"'; x=$?
n0=$(nlog); req PUT /api/v1/hosts/h0/incus/profiles/kit '{"description":"","cloud_init":"packages: [git]"}'; c=$RC
[ "$x" = 0 ] && [ "$c" = 400 ] && [ "$(nlog)" = "$n0" ]
check "incus profiles: one there is keeps its devices and other keys, a new one is made, a cloud-init with no #cloud-config line is refused" $?

req POST /api/v1/hosts/h0/incus/instances/m1/start; a=$RC
[ "$a" = 200 ] && last | grep -q '^PUT /1.0/instances/m1/state?project=dash-1 .*"action": "start"' && waited
check "incus start: 200, a PUT of the state with start" $?

req POST /api/v1/hosts/h0/incus/instances/m1/stop; a=$RC
[ "$a" = 200 ] && last | grep -q '"action": "stop"'
check "incus stop: 200, a PUT of the state with stop" $?

n0=$(nlog); codes=""
for body in '{"name":"../x","profile":"default","image":"abc123def4567890"}' '{"name":"a b","profile":"default","image":"abc123def4567890"}' \
  '{"name":"a?b","profile":"default","image":"abc123def4567890"}' '{"name":"w2","profile":"default","image":"../etc"}' \
  '{"name":"w3","profile":"default","image":"/x"}' '{"name":"w4","profile":"a/b","image":"abc123def4567890"}'; do
  req POST /api/v1/hosts/h0/incus/instances "$body"; codes="$codes$RC"
done
for n in '..%2Fx' 'a%20b' 'a%3Fb'; do req POST "/api/v1/hosts/h0/incus/instances/$n/start"; codes="$codes$RC"; done
[ "$codes" = 400400400400400400400400400 ] && [ "$(nlog)" = "$n0" ]
check "incus names and images: a wrong name or image is 400 and no request reaches Incus" $?


touch "$INC/fail"; req GET /api/v1/hosts/h0/incus/instances; a=$RC
rm -f "$INC/fail"
[ "$a" = 502 ] && [ "$(jq_ "d['ok']")" = False ] && [ "$(jq_ "d['error']")" = "the fake failed" ]
check "incus failure: 502 with the server's error text, ok false" $?

n0=$(nlog); chmod 644 "$IF/client.key"; req GET /api/v1/hosts/h0/incus/instances; a=$RC; e=$(jq_ "d['error']"); b=
for m in 640 620 610 604 602 601; do chmod "$m" "$IF/client.key"; req GET /api/v1/hosts/h0/incus/instances; b="$b$RC"; done
chmod 600 "$IF/client.key"
[ "$a" = 502 ] && [ "$e" = "client.key must give no access to the group or others (chmod 600)" ] \
  && [ "$b" = 502502502502502502 ] && [ "$(nlog)" = "$n0" ]
check "incus key: a key the group or others can read, write or run is refused (502), nothing sent" $?

# a record with a provider and no address: the centre adds none, a hosts file written by hand may hold one
python3 -I -c 'import json, os, sys
p = sys.argv[1]; d = json.load(open(p)); d.append({"name": "h9", "provider": "incus", "url": "", "project": ""})
json.dump(d, open(p + ".new", "w")); os.replace(p + ".new", p)' "$HOME/.config/agent-kit/centre/hosts.json"
n0=$(nlog); req GET /api/v1/hosts/h9/incus/instances; a=$RC
[ "$a" = 400 ] && [ "$(jq_ "d['error']")" = "Incus is not set: the host has no address" ] && [ "$(nlog)" = "$n0" ]; x=$?
req DELETE /api/v1/hosts/h9; b=$RC
[ "$x" = 0 ] && [ "$b" = 200 ]
check "incus host with no address: 400, it is not set, nothing sent" $?

[ "$(python3 -I -c 'import sys, ssl; sys.path.insert(0, sys.argv[1]); import incus
c = incus.ssl_context(sys.argv[2], {"incus_host": "h0"}); print(c.verify_mode == ssl.CERT_REQUIRED and c.check_hostname is False)' "$REPO/centre" "$HOME")" = True ] \
  && ! grep -q 'CERT_NONE' "$REPO/centre/incus.py"
check "incus tls: the context checks the server (CERT_REQUIRED), no CERT_NONE anywhere" $?

OWNER="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOWNERKEYFAKE owner@test"
req PUT /api/v1/settings "{\"grafana\":\"\",\"langfuse\":\"\",\"repo\":\"\",\"owner_key\":\"$OWNER\",\"install_cmd\":\"\"}"; a=$RC
req POST /api/v1/hosts/h0/incus/instances '{"name":"w2","profile":"default","image":"abc123def4567890"}'; b=$RC
body=$(last)
[ "$a$b" = 200201 ] && [ "${body#POST /1.0/instances}" != "$body" ] \
  && ! printf '%s' "$body" | grep -q -e 'ssh-' -e 'AAAA' -e 'OWNERKEYFAKE' -e 'agent-kit-centre'
check "incus no key: with the owner key set, a machine made in Incus gets no key, neither the owner's nor the centre's" $?

[ "$(python3 -I -c '
import json, signal, socket, sys, threading
signal.alarm(20)   # a request that ignores the timeout fails the case instead of hanging the suite
sys.path.insert(0, sys.argv[1]); import incus
seen = []
def fake(req, ctx, timeout):
    seen.append((req.get_method(), timeout, json.loads(req.data) if req.data else None))
    return b"{\"metadata\": {}}"
s = {"incus_url": "https://127.0.0.1:1", "incus_project": "", "incus_host": "h0"}
incus.OPEN = fake
incus.state(sys.argv[2], s, "m1", "stop"); incus.instances(sys.argv[2], s)
limits = seen == [("PUT", 15, {"action": "stop", "timeout": 30}), ("GET", 15, None)]
incus.OPEN = None; incus.TIMEOUT = 1
lsn = socket.socket(); lsn.bind(("127.0.0.1", 0)); lsn.listen(1)
held = []
threading.Thread(target=lambda: held.append(lsn.accept()), daemon=True).start()
got = incus.instances(sys.argv[2], dict(s, incus_url="https://127.0.0.1:%d" % lsn.getsockname()[1]))
print(limits and got["ok"] is False and got["error"].startswith("Incus did not answer"))
' "$REPO/centre" "$HOME")" = True ]
check "incus time limits: each request waits 15 s, a start or stop asks Incus for 30 s; a silent server is given up, not hung" $?

mkdir -p "$T/oldhome/.config/agent-kit/centre/incus" && printf crt > "$T/oldhome/.config/agent-kit/centre/incus/client.crt" \
  && printf key > "$T/oldhome/.config/agent-kit/centre/incus/client.key" \
  && printf '{"grafana": "https://g.example.net", "incus_url": "https://192.0.2.5:8443", "incus_project": "p1"}' > "$T/oldhome/.config/agent-kit/centre/settings.json"
python3 -I -c '
import json, os, stat, sys
sys.path.insert(0, sys.argv[1]); import incus, reach, store
home = sys.argv[2]; c = os.path.join(home, ".config/agent-kit/centre"); st = store.Store(c)
sets = lambda: json.load(open(os.path.join(c, "settings.json")))
one = st.adopt_incus(); again = st.adopt_incus()              # the fields stay until the files are copied
print(one, again, len(st.hosts()), "incus_url" in sets())
print(incus.adopt_old(home, one[0]), incus.adopt_old(home, one[0])); st.forget_incus()
h = st.host("incus"); d = os.path.join(c, "incus/hosts/incus")
print(st.adopt_incus(), h["url"], h["project"], h["provider"], sets())
print(open(os.path.join(d, "client.key")).read(), oct(stat.S_IMODE(os.stat(os.path.join(d, "client.key")).st_mode)), sorted(os.listdir(d)), os.path.isfile(os.path.join(c, "incus/client.key")))
open(os.path.join(c, "settings.json"), "w").write("{broken"); print(st.adopt_incus())
os.makedirs(os.path.join(sys.argv[3], "c")); st2 = store.Store(os.path.join(sys.argv[3], "c"))
st2.add_host("incus", provider="incus", url="https://192.0.2.9:8443")
json.dump({"incus_url": "https://192.0.2.5:8443"}, open(os.path.join(sys.argv[3], "c", "settings.json"), "w")); print(st2.adopt_incus(), st2.adopt_incus(), len(st2.hosts()))
json.dump({"incus_url": "ftp://x"}, open(os.path.join(sys.argv[3], "c", "settings.json"), "w")); print(st2.adopt_incus())
argv = reach._argv(home, {"access": "ssh", "address": "192.0.2.7", "user": "agent"}, "sh")[0]   # a record of before the port and the jump
print("-p" not in argv and not any("ProxyCommand" in w for w in argv))
' "$REPO/centre" "$T/oldhome" "$T/oldhome2" > "$T/adopt.out" 2>&1
printf '%s\n' "('incus', True) ('incus', True) 1 True" "True True" \
  "('', False) https://192.0.2.5:8443 p1 incus {'grafana': 'https://g.example.net', 'langfuse': '', 'repo': '', 'owner_key': '', 'install_cmd': '', 'ssh_key': '', 'ssh_user': ''}" \
  "key 0o600 ['client.crt', 'client.key'] True" "('', False)" "('incus-2', True) ('incus-2', True) 2" "('', True)" "True" | cmp -s - "$T/adopt.out" || { cat "$T/adopt.out"; false; }
check "incus of the old settings: it becomes a host of the list once, the fields kept until its certificate files are copied (the key for the owner only, the old ones kept); a taken name gets another, settings that cannot be read are left alone; a host record of before the port and the jump still works" $?

MARK="INCUSMARK$RANDOM$RANDOM"; printf '\n%s\n' "$MARK" >> "$IF/client.crt"; printf '\n%s\n' "$MARK" >> "$IF/client.key"
req GET /api/v1/hosts/h0/incus/instances; a=$RC
req POST /api/v1/hosts/h0/incus/instances/m1/stop; b=$RC
if grep -rqs "$MARK" "$T/body" "$T/centre.log" "$T/centre2.log" "$INC/requests.log" "$INC/fake.out"; then LEAK=1; else LEAK=0; fi
[ "$a$b" = 200200 ] && [ "$LEAK" = 0 ]
check "incus secrets: the certificate and key files never reach an answer, the centre's log or the fake's log" $?

# --- the hosts: an Incus added to the list gets its own certificate files, and the Incus paths are asked of it
HF="${IF%/h0}/h1"
req POST /api/v1/hosts "{\"name\":\"h1\",\"provider\":\"incus\",\"url\":\"https://127.0.0.1:$IP\",\"project\":\"dash-1\"}"; a=$RC
[ "$a" = 201 ] && [ "$(jq_ "(d['enroll']['ok'], d['enroll']['certificate'].startswith('-----BEGIN CERTIFICATE'), len(d['enroll']['fingerprint']), 'dash-1' in d['enroll']['trust'], d['host']['provider'], d['host']['access'])")" = "(True, True, 64, True, 'incus', '')" ] \
  && ! grep -q "PRIVATE KEY" "$T/body" && [ "$(stat -c %a "$HF/client.key")" = 600 ] && [ "$(stat -c %a "$HF")" = 700 ] \
  && cmp -s <(openssl x509 -in "$HF/server.crt" -outform der) <(openssl x509 -in "$INC/server.crt" -outform der)
check "hosts add: 201, the centre's own key and certificate made for the host, the server's certificate pinned, no key in the answer" $?

cp "$HF/client.crt" "$T/h1.crt"
req POST /api/v1/hosts "{\"name\":\"h1\",\"provider\":\"incus\",\"url\":\"https://127.0.0.1:$IP\"}"; a=$RC
req POST /api/v1/hosts '{"name":"h2","provider":"incus","url":"http://127.0.0.1:1"}'; b=$RC
req POST /api/v1/hosts '{"name":"h2","provider":"vmware","url":"https://127.0.0.1:1"}'; c=$RC
req POST /api/v1/hosts '{"name":"h2","provider":"incus"}'; f=$RC
req GET /api/v1/hosts/h1; e=$RC
[ "$a$b$c$f$e" = 400400400400200 ] && [ "$(jq_ "(d['trusted'], d['host']['files']['client.key'])")" = "({'ok': True, 'trusted': True}, True)" ] \
  && cmp -s "$HF/client.crt" "$T/h1.crt"
check "hosts: a name twice, an http address, an unknown provider and an Incus with no address are 400; a host read says the server lets the centre in, its certificate kept" $?

grep -q "PRIVATE KEY" "$T/body"; k=$?
req GET /api/v1/hosts; a=$RC; x=$(jq_ "[(h['name'], h['files']['client.key']) for h in d['hosts'] if h['name'] in ('h1', 'h2')]")
grep -q "PRIVATE KEY" "$T/body"; k2=$?
[ "$a" = 200 ] && [ "$x" = "[('h1', True)]" ] && [ "$k$k2" = 11 ]
check "hosts: a host and the list say which certificate files a host has and hold no key; a refused host is not in the list" $?

req GET /api/v1/hosts/h1/incus/instances; a=$RC
[ "$a" = 200 ] && [ "$(jq_ "d['instances'][0]['name']")" = m1 ] && last | grep -q '^GET /1.0/instances?recursion=2&project=dash-1 '; x=$?
req GET /api/v1/hosts/nope/incus/instances; b=$RC
req GET /api/v1/hosts/h0/incus/instances; c=$RC
[ "$x" = 0 ] && [ "$b" = 404 ] && [ "$c" = 200 ]
check "hosts incus: the Incus paths under a host ask that host with its project; an unknown host is 404; the path with no host does not" $?

n0=$(nlog); chmod 644 "$HF/client.key"; req GET /api/v1/hosts/h1/incus/instances; a=$RC; n1=$(nlog); req GET /api/v1/hosts/h0/incus/instances; b=$RC
chmod 600 "$HF/client.key"
req POST /api/v1/hosts "{\"name\":\"h3\",\"provider\":\"incus\",\"url\":\"https://127.0.0.1:$IP\"}"; c=$RC
req GET /api/v1/hosts/h3/incus/instances; e=$RC
[ "$a$b$c$e" = 502200201200 ] && [ "$n1" = "$n0" ] && last | grep -q '^GET /1.0/instances?recursion=2&project=default '; x=$?
req DELETE /api/v1/hosts/h3; f=$RC
[ "$x" = 0 ] && [ "$f" = 200 ]
check "hosts incus: each host is asked with the files of its own folder; a host with no project asks the project default" $?

n0=$(nlog); mv "$HF/client.crt" "$T/h1.crt.away"; req GET /api/v1/hosts/h1/incus/instances; a=$RC; e=$(jq_ "d['error']"); n1=$(nlog)
req GET /api/v1/hosts/h0/incus/instances; b=$RC
mv "$T/h1.crt.away" "$HF/client.crt"; req GET /api/v1/hosts/h1/incus/instances; c=$RC
[ "$a$b$c" = 502200200 ] && [ "$n1" = "$n0" ] \
  && [ "$e" = "the client certificate and its key are not there: put client.crt and client.key in ~/.config/agent-kit/centre/incus/hosts/h1" ]
check "hosts incus: a host with no client certificate is 502, the answer names the host's own folder, nothing is sent" $?

mkdir "$T/tinykit" && git -C "$T/tinykit" init -q && echo x > "$T/tinykit/f" && git -C "$T/tinykit" add f \
  && git -C "$T/tinykit" -c user.name=t -c user.email=t@example.com commit -q -m one
touch "$INC/exec"; n0=$(nlog)
python3 -I -c 'import json, sys
sys.path.insert(0, sys.argv[1]); import incus
s = {"incus_url": sys.argv[3], "incus_project": "dash-1", "incus_host": "h1"}
print(json.dumps(incus.install_kit(sys.argv[2], s, "m1", sys.argv[4])))
print(json.dumps(incus.install_kit(sys.argv[2], s, "m 1", sys.argv[4])))
print(json.dumps(incus.install_kit(sys.argv[2], s, "m1", sys.argv[4] + "/none")))' "$REPO/centre" "$HOME" "https://127.0.0.1:$IP" "$T/tinykit" > "$T/kit.out"
[ "$(sed -n 1p "$T/kit.out")" = '{"ok": true, "done": true, "return": 1, "output": "Sign in to Claude: run claude auth login\n"}' ] \
  && sed -n 2p "$T/kit.out" | grep -q '"invalid": true' && sed -n 3p "$T/kit.out" | grep -q '"ok": false' \
  && tail -n +$((n0+1)) "$INC/requests.log" | grep -q '"POST", "path": "/1.0/instances/m1/files?path=%2Ftmp%2Fagent-kit.bundle&project=dash-1"' \
  && tail -n +$((n0+1)) "$INC/requests.log" | grep '/1.0/instances/m1/exec' | grep -q 'kit setup --no-update --no-start' \
  && ! tail -n +$((n0+1)) "$INC/requests.log" | grep -q '"GET", "path": "/etc/passwd'
check "kit install: the bundle put into the machine, the set-up run there, its exit code and output given; a log path that is not one is not read; a wrong name or copy sends nothing more" $?

req POST /api/v1/hosts/h1/incus/instances/m1/kit; a=$RC; rm "$INC/exec"
[ "$a" = 200 ] && [ "$(jq_ "(d['done'], d['return'])")" = "(True, 1)" ]
check "kit install: the route of a host packs the centre's own copy and runs the set-up" $?

# --- a host the centre reaches itself: over SSH with the centre's own key, or this machine
req POST /api/v1/hosts '{"name":"s1","access":"ssh","address":"192.0.2.7","user":"agent"}'; a=$RC
[ "$a" = 201 ] && [ "$(jq_ "(d['host']['access'], d['host']['provider'], d['key']['public'].startswith('ssh-ed25519 '), 'authorized_keys' in d['key']['authorize'], 'enroll' in d, 'files' in d['host'])")" = "('ssh', '', True, True, False, False)" ] \
  && ! grep -q "PRIVATE KEY" "$T/body"; x=$?
req POST /api/v1/hosts '{"name":"s2","access":"ssh","address":"192.0.2.7"}'; b=$RC
req POST /api/v1/hosts '{"name":"s2","access":"ssh","address":"-oProxyCommand=x","user":"agent"}'; c=$RC
req POST /api/v1/hosts '{"name":"s2","access":"telnet"}'; e=$RC
req POST /api/v1/hosts '{"name":"s2"}'; f=$RC
n0=$(nlog); req GET /api/v1/hosts/s1/incus/instances; g=$RC
[ "$x" = 0 ] && [ "$b$c$e$f$g" = 400400400400400 ] && [ "$(jq_ "d['error']")" = "this host holds no machines: it has no provider" ] \
  && [ "$(nlog)" = "$n0" ]
check "hosts ssh: added with an address and a user, the answer has the centre's public key and no private one; no user, an address that is an option, an unknown access and no role at all are 400; it has no Incus paths, and nothing is sent to an Incus for it" $?

# the "machine" has a claude that is signed in and a gh that is not; they are asked by `auth status` and nothing else
mkdir -p "$T/fake/remote/.local/bin" && printf '#!/bin/sh\necho "$*" >> "$HOME/claude.words"\n[ "$*" = "auth status" ]\n' > "$T/fake/remote/.local/bin/claude" \
  && printf '#!/bin/sh\necho secret-account\nexit 1\n' > "$T/fake/remote/.local/bin/gh" && chmod +x "$T/fake/remote/.local/bin/claude" "$T/fake/remote/.local/bin/gh"
req GET /api/v1/hosts/s1; a=$RC; r1=$(jq_ "d['reached']")
tail -n 1 "$T/fake/ssh.log" > "$T/ssh.last"
touch "$T/fake/down"; req GET /api/v1/hosts/s1; b=$RC; r2=$(jq_ "d['reached']"); rm "$T/fake/down"
[ "$a$b" = 200200 ] && [ "$r1" = "{'ok': True, 'reached': True, 'kit': False, 'commit': '', 'claude': 'in', 'github': 'out'}" ] \
  && [ "$r2" = "{'ok': False, 'error': 'agent@host: Permission denied (publickey).'}" ] \
  && grep -q '"-F", "/dev/null", "-o", "ForwardAgent=no", "-o", "BatchMode=yes"' "$T/ssh.last" && grep -q '"agent@192.0.2.7", "--", "sh"\]' "$T/ssh.last" \
  && grep -q "UserKnownHostsFile=$HOME/.config/agent-kit/centre/ssh/known_hosts" "$T/ssh.last"
check "hosts ssh: a host read says whether it answers and has the kit; the script goes to sh by the input, the host key into the centre's own file; a refused sign-in is its last line" $?

[ "$(cat "$T/fake/remote/claude.words")" = "auth status" ] && ! grep -q secret-account "$T/body"
check "hosts ssh: the sign-ins of Claude and of GitHub are told as in or out, by the programs' exit codes; what they print stays on the host" $?

req POST /api/v1/hosts '{"name":"s3","access":"ssh","address":"192.0.2.9","user":"agent","port":"2222","jump":"hop@192.0.2.1:2200"}'; a=$RC
p1=$(jq_ "(d['host']['port'], d['host']['jump'], 'jump host, as the user hop' in d['key']['authorize'])")
req GET /api/v1/hosts/s3; tail -n 1 "$T/fake/ssh.log" > "$T/ssh.last"
req POST /api/v1/hosts '{"name":"s4","access":"ssh","address":"192.0.2.9","user":"agent","port":"70000"}'; b=$RC
req POST /api/v1/hosts '{"name":"s4","access":"ssh","address":"192.0.2.9","user":"agent","jump":"hop@x -oProxyCommand=y"}'; c=$RC
req POST /api/v1/hosts '{"name":"s4","access":"ssh","address":"192.0.2.9","user":"agent","jump":"192.0.2.1"}'; e=$RC
req DELETE /api/v1/hosts/s3; f=$RC
[ "$a$b$c$e$f" = 201400400400200 ] && [ "$p1" = "(2222, 'hop@192.0.2.1:2200', True)" ] \
  && grep -q '"-p", "2222", "agent@192.0.2.9", "--", "sh"\]' "$T/ssh.last" \
  && grep -q "ProxyCommand=[^\"]* -F /dev/null [^\"]*UserKnownHostsFile=$HOME/.config/agent-kit/centre/ssh/known_hosts [^\"]* -i [^\"]*id_ed25519 -p 2200 -W '\[%h\]:%p' hop@192.0.2.1\"" "$T/ssh.last"
check "hosts ssh: a port and a jump host are kept and used: the jump is entered with the centre's key and its own known_hosts, no user config; a port out of range and a jump that is not USER@HOST[:PORT] are 400" $?

mkdir "$T/localhome" "$T/tinykit/bin" && printf '#!/bin/sh\necho "kit set up: $*"\nexit 1\n' > "$T/tinykit/bin/kit" && chmod +x "$T/tinykit/bin/kit" \
  && git -C "$T/tinykit" add bin && git -C "$T/tinykit" -c user.name=t -c user.email=t@example.com commit -q -m two
CENTRE_SSH="$T/fake/ssh" CENTRE_SSH_KEYGEN="$T/fake/ssh-keygen" FAKE_SSH_DIR="$T/fake" python3 -I -c 'import json, sys
sys.path.insert(0, sys.argv[1]); import reach
h = {"name": "s1", "access": "ssh", "address": "192.0.2.7", "user": "agent"}
print(json.dumps(reach.install_kit(sys.argv[2], h, sys.argv[3])))
print(json.dumps(reach.install_kit(sys.argv[2], h, sys.argv[3])))
print(json.dumps(reach.state(sys.argv[2], h)["kit"]))
print(json.dumps(reach.put_file(sys.argv[2], h, "../x", b"1")))
print(json.dumps(reach.run(sys.argv[2], {"name": "p", "provider": "incus"}, "true")))
l = {"name": "here", "access": "local"}
print(json.dumps([reach.state(sys.argv[4], l)["kit"], reach.install_kit(sys.argv[4], l, sys.argv[3])["return"], reach.state(sys.argv[4], l)["kit"]]))' \
  "$REPO/centre" "$HOME" "$T/tinykit" "$T/localhome" > "$T/reach.out" 2>&1 </dev/null || cat "$T/reach.out"
[ "$(sed -n 1p "$T/reach.out")" = '{"ok": true, "done": true, "return": 1, "output": "kit set up: setup --no-update --no-start\n"}' ] \
  && [ "$(sed -n 2p "$T/reach.out")" = "$(sed -n 1p "$T/reach.out")" ] && [ "$(sed -n 3p "$T/reach.out")" = true ] \
  && sed -n 4p "$T/reach.out" | grep -q '"invalid": true' && sed -n 5p "$T/reach.out" | grep -q '"invalid": true' \
  && [ "$(sed -n 6p "$T/reach.out")" = '[false, 1, true]' ] && [ ! -e "$T/fake/remote/.agent-kit-centre.bundle" ] \
  && [ -x "$T/fake/remote/.agent-kit/bin/kit" ] && [ -x "$T/localhome/.agent-kit/bin/kit" ]
check "reach: the kit put on a host over SSH and on this machine and set up there, twice the same; the bundle removed; a path out of the home and a host with no access send nothing" $?

# a claude that gives no answer and does not end when asked to, a gh that says no at once; no `timeout` on the PATH
mkdir -p "$T/latehome/.local/bin" "$T/latebin" && printf '#!/bin/sh\ntrap "" TERM INT HUP\nexec sleep 40\n' > "$T/latehome/.local/bin/claude" \
  && printf '#!/bin/sh\nexit 130\n' > "$T/latehome/.local/bin/gh" && chmod +x "$T/latehome/.local/bin/claude" "$T/latehome/.local/bin/gh"
for p in sh sleep kill git; do ln -s "$(command -v $p)" "$T/latebin/$p"; done
s0=$(date +%s)
PATH="$T/latebin" "$(command -v python3)" -I -c 'import json, sys
sys.path.insert(0, sys.argv[1]); import reach
print(json.dumps(reach.state(sys.argv[2], {"name": "here", "access": "local"})))' "$REPO/centre" "$T/latehome" > "$T/late.out" 2>&1 </dev/null
took=$(( $(date +%s) - s0 ))
[ "$(cat "$T/late.out")" = '{"ok": true, "reached": true, "kit": false, "commit": "", "claude": "late", "github": "out"}' ] && [ "$took" -ge 4 ] && [ "$took" -le 12 ]
check "reach: a sign-in that gives no answer is killed after 5 seconds by the shell itself and told as late; one that ends with a code above 128 by itself is out, not late; the host is reached all the same ($took s)" $?

CENTRE_SSH="$T/fake/ssh" CENTRE_SSH_KEYGEN="$T/fake/ssh-keygen" FAKE_SSH_DIR="$T/fake" python3 -I -c 'import json, sys
sys.path.insert(0, sys.argv[1]); import reach
d, home = sys.argv[3], sys.argv[2]
def said(jump, address, words):
    open(d + "/down", "w").write(words)
    return reach.state(home, {"name": "j", "access": "ssh", "address": address, "user": "agent", "jump": jump})["error"]
end = "Connection closed by UNKNOWN port 65535\n"
print(said("hop@192.0.2.1", "192.0.2.9", "hop@192.0.2.1: Permission denied (publickey).\n" + end))
print(said("hop@192.0.2.1:2200", "192.0.2.15", "ssh: connect to host 192.0.2.15 port 22: No route to host\n" + end))
print(said("hop@gate", "gate2.example", "ssh: Could not resolve hostname gate2.example: no such name\n" + end))
print(said("hop@192.0.2.1", "192.0.2.9", "Host key verification failed.\n" + end))
print(said("hop@192.0.2.1", "192.0.2.9", "agent@192.0.2.9: Permission denied (publickey).\n"))
print(said("hop@192.0.2.1", "192.0.2.9", "kex_exchange_identification: Connection closed by 192.0.2.1 port 22\n" + end))
print(said("hop@GATE", "192.0.2.9", "ssh: connect to host gate port 22: Connection refused\n" + end))' \
  "$REPO/centre" "$HOME" "$T/fake" > "$T/jump.out" 2>&1 </dev/null; rm -f "$T/fake/down"
[ "$(sed -n 1p "$T/jump.out")" = "the jump host: hop@192.0.2.1: Permission denied (publickey)." ] \
  && [ "$(sed -n 2p "$T/jump.out")" = "no way through the jump host (ssh does not say whether it or the host behind it refused): ssh: connect to host 192.0.2.15 port 22: No route to host" ] \
  && [ "$(sed -n 3p "$T/jump.out")" = "no way through the jump host (ssh does not say whether it or the host behind it refused): ssh: Could not resolve hostname gate2.example: no such name" ] \
  && [ "$(sed -n 4p "$T/jump.out")" = "no way through the jump host (ssh does not say whether it or the host behind it refused): Host key verification failed." ] \
  && [ "$(sed -n 5p "$T/jump.out")" = "agent@192.0.2.9: Permission denied (publickey)." ] \
  && [ "$(sed -n 6p "$T/jump.out")" = "the jump host: kex_exchange_identification: Connection closed by 192.0.2.1 port 22" ] \
  && [ "$(sed -n 7p "$T/jump.out")" = "the jump host: ssh: connect to host gate port 22: Connection refused" ]
check "reach: a failure on the way through a jump host is laid on the jump host only when ssh names it as a whole word, in any case of letters; a line about another machine whose name begins the same, or one that names none, is not" $?

touch "$T/fake/no-setup" "$T/fake/hold"; req POST /api/v1/hosts/s1/kit; a=$RC; job=$(jq_ "d['id']"); st=$(jq_ "d['state']")
req POST /api/v1/hosts/s1/kit; two=$RC; rm "$T/fake/hold"
for _ in $(seq 50); do req GET "/api/v1/hosts/s1/kit/$job"; [ "$(jq_ "d['state']")" = running ] || break; sleep 0.2; done
b=$RC; end=$(jq_ "(d['state'], d['result']['return'], d['result']['output'])")
req GET "/api/v1/hosts/h1/kit/$job"; c=$RC
req POST /api/v1/hosts/h1/kit; e=$RC; rm "$T/fake/no-setup"
[ "$a$b$c$e$two" = 202200404400409 ] && [ "$st" = running ] && [ "$end" = "('done', 0, 'the fake ran no set-up\n')" ]
check "hosts kit: the install of a host is a job, read until it ends with the set-up's exit code and output; a second install of a host while one runs is 409; a job is read under its own host; a host with no access has no install" $?

# the agents of a host: a fake kit in the "machine" of the fake ssh logs its words and answers as the kit does
K="$T/fake/remote/.agent-kit/bin"; mkdir -p "$K"; rm -f "$K/kit"
cat > "$K/kit" <<'KIT'
#!/bin/bash
echo "$*" >> "$HOME/kit.log"
case "$1" in
  list) if [ "${2:-}" = --json ] && [ ! -e "$HOME/old-list" ]; then
      echo '{"running": [{"id": "ab12", "project": "demo", "agent": "dev"}], "ended": [{"id": "cd34", "project": "demo", "agent": null, "ended": "2026-01-02T10:15:00+00:00", "words": "fix \u001b[2Jit"}, {"id": "x", "project": "demo", "agent": null, "ended": "2026-01-02T10:15:00+00:00", "words": ""}]}'
    else printf '%-6s %s\n' ID PROJECT ab12 demo; echo "open one: kit attach ID"; fi ;;
  start) [ "$2" = broken ] && { echo "kit start: no agent of that name"; exit 2; }; echo started ;;
  kill) echo stopped ;;
  restart) [ "$2" = cd34 ] && { echo "kit restart: no session cd34 of the kit (kit list)" >&2; exit 2; }; echo "restarted $2; open it: kit attach $2" ;;
  chat) [ -e "$HOME/old-chat" ] && { echo "kit: unknown command chat"; echo "usage: kit COMMAND"; exit 2; }
    [ "$2" = cd34 ] && { echo "kit chat: no session cd34 of the kit (kit list)" >&2; exit 2; }
    cat "$HOME/chat.jsonl" ;;
  say) cat > "$HOME/say.txt"
    [ -e "$HOME/busy" ] && { echo "kit say: $2 is not idle: at work, at a question, or a message typed and not sent; nothing was typed" >&2; exit 75; }
    echo "sent to $2" ;;
  task) case "$2" in
      list) [ -e "$HOME/old-kit" ] && { echo "usage: kit task COMMAND" >&2; exit 2; }
        [ -e "$HOME/broken-kit" ] && { echo "Traceback (most recent call last):" >&2; echo "$(cat "$HOME/broken-kit")" >&2; exit 1; }
        [ -e "$HOME/warns-kit" ] && { cat "$HOME/tasks.json"; echo "kit: a warning that comes after the list" >&2; exit 0; }
        cat "$HOME/tasks.json" ;;
      add) cat > "$HOME/said.txt"; echo 7 ;;
      answer) cat > "$HOME/said.txt"; [ "$4" = 9 ] && { echo "kit task: task 9 is done; only a task that asked is answered"; exit 1; }
        echo "task $4 answered; it goes on now" ;;
      run) echo "the open tasks of $3: one after another, to $4" ;;
      show) [ "$4" = 9 ] && { echo "kit task: no task 9 in $3" >&2; exit 1; }
        [ -e "$HOME/long-task" ] && { head -c 70000 /dev/zero | tr '\0' x; echo; echo "its end"; exit 0; }
        printf -- '---\nid: %s\nstate: open\n---\n## Goal\n\nthe menu\n' "$4" ;;
      give) [ "$5" = nobody ] && { echo "kit start: no agent of that name" >&2; exit 2; }; echo "task $4 given to $5" ;;
      drop) echo "task $4: open -> dropped" ;;
      import) printf '%s\n' "$@" > "$HOME/import.words"
        [ "$5" = acme/open ] && { echo "kit task: acme/open is public: anyone can open an issue there"; exit 1; }
        echo "2 tasks added (4 to 5)" ;;
    esac ;;
  autostart) case "$2" in
      list) [ -e "$HOME/old-kit" ] && { echo "kit autostart: unknown option list" >&2; exit 2; }
        cat "$HOME/autostart.json" ;;
      on|off) [ "$3" = gone ] && { echo "kit autostart: no project gone in ~/.config/agent-kit/config.json; kit start gone adds it" >&2; exit 2; }
        shift 2; echo "kit autostart: $*" ;;
      "") echo "kit autostart: demo"; echo "started ab12; open it: kit attach ab12" ;;
    esac ;;
esac
KIT
chmod +x "$K/kit"
req GET /api/v1/hosts/s1/agents; a=$RC; got=$(jq_ "(d['kit'], d['sessions'], d['ended'])")
touch "$T/fake/remote/old-list"; req GET /api/v1/hosts/s1/agents; old=$(jq_ "(d['sessions'], d['ended'])"); rm "$T/fake/remote/old-list"
req POST /api/v1/hosts/s1/agents '{"project":"demo","agent":"dev"}'; b=$RC; ret=$(jq_ "d['return']")
req POST /api/v1/hosts/s1/agents '{"project":"zog88/demo"}'; c=$RC
req POST /api/v1/hosts/s1/agents '{"project":"broken"}'; e=$RC; said=$(jq_ "(d['return'], d['said'])")
req DELETE /api/v1/hosts/s1/agents/ab12; f=$RC
[ "$a$b$c$e$f" = 200200200200200 ] && [ "$ret" = 0 ] \
  && [ "$got" = "(True, [{'id': 'ab12', 'project': 'demo', 'agent': 'dev'}], [{'id': 'cd34', 'project': 'demo', 'agent': None, 'ended': '2026-01-02T10:15:00+00:00', 'words': 'fix [2Jit'}])" ] \
  && [ "$old" = "([{'id': 'ab12', 'project': 'demo', 'agent': None}], [])" ] \
  && [ "$said" = "(2, 'kit start: no agent of that name')" ] && [ -d "$T/fake/remote/demo" ] && [ ! -e "$T/fake/remote/zog88" ] \
  && [ "$(cat "$T/fake/remote/kit.log")" = "list --json
list --json
start demo --agent dev --new
start zog88/demo --new
start broken --new
kill ab12" ]
check "agents of a host: the sessions listed, the running and the ended ones by kit list --json, each value checked, the running ones of an older kit by its text; one started in a folder made for it or from a repository, one stopped; a kit that says no is told with its words" $?

n0=$(wc -l < "$T/fake/remote/kit.log")
for bad in '{"project":"a b"}' '{"project":"x; touch pwned"}' '{"project":"../x"}' '{"project":"-rf"}' '{"project":"a/b/c"}' \
  '{"project":"demo","agent":"dev; id"}' '{"project":"$(id)"}' '{"project":5}' '{}'; do
  req POST /api/v1/hosts/s1/agents "$bad"; [ "$RC" = 400 ] || echo "not refused: $bad"
done > "$T/bad.out"
req DELETE '/api/v1/hosts/s1/agents/ab1%3B'; a=$RC; req DELETE /api/v1/hosts/s1/agents/ABCD; b=$RC
req GET /api/v1/hosts/h1/agents; c=$RC; req GET /api/v1/hosts/none/agents; e=$RC
[ ! -s "$T/bad.out" ] && [ "$a$b$c$e" = 400400400404 ] && [ "$(wc -l < "$T/fake/remote/kit.log")" = "$n0" ] && [ ! -e "$T/fake/remote/pwned" ]
check "agents of a host: a project, an agent or an ID that is not a plain name is refused and nothing runs; a host with no access and an unknown host have no agents" $?

# a session's chat and restart (decision 22): the fake kit prints a conversation as kit chat does, the head last;
# its first line cut, as the centre's tail may cut it, and lines not of the kit's form
R="$T/fake/remote"
python3 -I -c 'import json
rows = [{"at": 0, "who": "you", "text": "first"}, {"at": 90, "who": "agent", "text": "x" * 12000, "tools": ["Bash: ls", 5], "pictures": 0, "cut": True, "time": "2026-12-06T13:33:11.139Z"},
        {"at": 200, "who": "you", "text": "look", "tools": [], "pictures": 2}, {"at": -1, "who": "you", "text": "bad at"},
        {"at": 300, "who": "system", "text": "no one"}, "junk", {"at": 400, "who": "agent", "text": None, "tools": "Bash"}]
print("ut\": 7}")                                        # the end of a line whose start the tail left out
for r in rows: print(json.dumps(r))
print("not json")
print(json.dumps({"session": "ab12", "conversation": "5ecec735-0000-4000-8000-000000000001", "state": "idle", "next": 512, "more": 3, "count": 9}))' > "$R/chat.jsonl"
n0=$(wc -l < "$R/kit.log")
req GET /api/v1/hosts/s1/agents/ab12/chat; a=$RC
got=$(jq_ "(d['return'], d['conversation'], d['state'], d['next'], d['more'], [(m['at'], m['who'], len(m['text']), m['tools'], m['pictures'], m['cut']) for m in d['messages']], 'output' in d)")
req GET /api/v1/hosts/s1/agents/ab12/chat/5ecec735-0000-4000-8000-000000000001:512; b=$RC
req GET /api/v1/hosts/s1/agents/cd34/chat; c=$RC; no=$(jq_ "(d['return'], d['said'])")
touch "$R/old-chat"; req GET /api/v1/hosts/s1/agents/ab12/chat; e=$RC; old=$(jq_ "d['error']"); rm "$R/old-chat"
words='Go on; $(touch pwned) `touch pwned` '"'"'q'"'"' "d" \ && touch pwned
второй ряд'
S() { python3 -I -c 'import json, sys; print(json.dumps({"text": sys.argv[1]}))' "$1"; }
req POST /api/v1/hosts/s1/agents/ab12/say "$(S "$words")"; f=$RC; sent=$(jq_ "(d['return'], d['output'])"); one=$(cat "$R/say.txt")
touch "$R/busy"; req POST /api/v1/hosts/s1/agents/ab12/say "$(S "go on")"; g=$RC; busy=$(jq_ "(d['return'], d['said'])"); rm "$R/busy"
req POST /api/v1/hosts/s1/agents/ab12/restart; h=$RC; again=$(jq_ "(d['return'], d['output'])")
req POST /api/v1/hosts/s1/agents/cd34/restart; i=$RC; gone=$(jq_ "(d['return'], d['said'])")
[ "$a$b$c$e$f$g$h$i" = 200200200502200200200200 ] && [ "$got" = "(0, '5ecec735-0000-4000-8000-000000000001', 'idle', 512, 8, [(0, 'you', 5, [], 0, False), (90, 'agent', 10000, ['Bash: ls'], 0, True), (200, 'you', 4, [], 2, False), (400, 'agent', 0, [], 0, False)], False)" ] \
  && [ "$no" = "(2, 'kit chat: no session cd34 of the kit (kit list)')" ] && [ "$old" = "the kit there has no chat yet: update it" ] \
  && [ "$sent" = "(0, 'sent to ab12\n')" ] && [ "$one" = "$words" ] && [ ! -e "$R/pwned" ] && [ ! -e pwned ] \
  && [ "$busy" = "(75, 'kit say: ab12 is not idle: at work, at a question, or a message typed and not sent; nothing was typed')" ] \
  && [ "$again" = "(0, 'restarted ab12; open it: kit attach ab12\n')" ] && [ "$gone" = "(2, 'kit restart: no session cd34 of the kit (kit list)')" ] \
  && [ "$(tail -n +$((n0+1)) "$R/kit.log")" = "chat ab12
chat ab12 --after 5ecec735-0000-4000-8000-000000000001:512
chat cd34
chat ab12
say ab12 -
say ab12 -
restart ab12
restart cd34" ]
check "agents of a host: a session's conversation read, only what the kit's form has, the head from the last line, the lines it printed and not given counted; the next read from the byte given; a message sent as typed, which no shell reads; a busy session said so; a restart; a kit that says no, or is too old for the chat, is told" $?

# the MCP server (panel-orchestrator): /mcp of the same centre, the page's network rules, then always a key of its own
mreq() {   # mreq KEY BODY [CURL ARGS...]: RC and OUT of a POST to /mcp
  local key="$1" body="$2" auth=(); shift 2
  [ -n "$key" ] && auth=(-H "Authorization: Bearer $key")
  RC=$(curl -s -o "$T/body" -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' "${auth[@]}" "$@" --data-binary "$body" "$B/mcp"); OUT=$(cat "$T/body")
}
CALL() { printf '{"jsonrpc":"2.0","id":%s,"method":"tools/call","params":{"name":"%s","arguments":%s}}' "$1" "$2" "$3"; }
TXT="json.loads(d['result']['content'][0]['text'])"
MK=$(python3 -I -B "$REPO/centre/centre.py" mcp-key add bot manage 2>/dev/null)
RK=$(python3 -I -B "$REPO/centre/centre.py" mcp-key add peek read demo 2>/dev/null)
OWN=$(cat "$HOME/.config/agent-kit/centre/key"); n0=$(wc -l < "$R/kit.log")
PING='{"jsonrpc":"2.0","id":1,"method":"ping"}'
mreq "" "$PING"; a=$RC; mreq "$OWN" "$PING"; b=$RC; mreq "$MK" "$PING" -H 'Origin: http://evil.example'; c=$RC
mreq "$MK" '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}'
e=$RC; ver=$(jq_ "(d['result']['protocolVersion'], d['result']['serverInfo']['name'])")
mreq "$MK" '{"jsonrpc":"2.0","method":"notifications/initialized"}'; f=$RC; empty=$OUT
mreq "$RK" '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'; g=$RC; tools=$(jq_ "[t['name'] for t in d['result']['tools']]")
mreq "$RK" "$(CALL 3 sessions '{"host":"s1"}')"; h=$RC; ses=$(jq_ "$TXT['sessions']")
mreq "$RK" "$(CALL 4 say '{"host":"s1","session":"ab12","text":"hi"}')"; i=$RC; low=$(jq_ "d['result']['isError']")
mreq "$MK" "$(CALL 5 restart '{"host":"s1","session":"ab12"}')" -H 'X-Agent-Kit-Session: ab12'; j=$RC; self=$(jq_ "d['result']['content'][0]['text']")
mreq "$MK" "$(CALL 6 say '{"host":"s1","session":"ab12","text":"twelve bytes"}')" -H 'X-Agent-Kit-Session: cd34'; k=$RC
sent=$(jq_ "($TXT['return'], $TXT['began'], d['result']['isError'])"); typed=$(cat "$R/say.txt")
mreq "$MK" "$(CALL 7 start '{"host":"s1","project":"fresh","agent":"dev"}')"; l=$RC
mreq "$MK" "$(CALL 8 start '{"host":"s1","project":"acme/fresh"}')"; m=$RC; owner=$(jq_ "d['result']['isError']")
get=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $MK" "$B/mcp")
python3 -I -B "$REPO/centre/centre.py" mcp-key remove bot 2>/dev/null; mreq "$MK" "$PING"; o=$RC
ML="$HOME/.config/agent-kit/centre/mcp.log"
[ "$a$b$c$e$f$g$h$i$j$k$l$m$get$o" = 401401403200202200200200200200200200405401 ] && [ -z "$empty" ] \
  && [ "$ver" = "('2025-03-26', 'agent-kit-centre')" ] && [ "$tools" = "['hosts', 'sessions', 'read', 'tasks', 'task']" ] \
  && [ "$ses" = "[{'id': 'ab12', 'project': 'demo', 'agent': 'dev'}]" ] && [ "$low" = True ] \
  && [ "$self" = "refused: a session does not restart a session with your own ID, on any host. Ask the owner" ] \
  && [ "$sent" = "(0, False, False)" ] && [ "$typed" = "twelve bytes" ] && [ "$owner" = True ] && [ ! -e "$R/fresh" ] \
  && [ "$(tail -n +$((n0+1)) "$R/kit.log")" = "list --json
say ab12 -
start fresh --agent dev --new --known" ] \
  && grep -q '"key": "bot", "tool": "say", "host": "s1", "session": "ab12", "bytes": 12, "exit": 0, "result": "done"' "$ML" \
  && grep -q '"key": "peek", "tool": "say", .*"result": "refused"' "$ML" && grep -q '"tool": "restart", .*"result": "refused"' "$ML" \
  && grep -q '"tool": "start", "host": "s1", "project": "acme/fresh", "why": .*"result": "refused"' "$ML" \
  && ! grep -q twelve "$ML" && ! grep -qF "$MK" "$ML" && [ "$(stat -c %a "$ML")" = 600 ] \
  && ! grep -qF "$MK" "$HOME/.config/agent-kit/centre/mcp-keys.json" && ! grep -qF "$RK" "$HOME/.config/agent-kit/centre/mcp-keys.json"
check "mcp: no key, the centre's own key, another site's Origin are refused; a read key lists five tools and a host's sessions of its project, and may not say; a session may not restart itself; a message typed, logged by its length; start only by --known, with no folder made and no owner/name; GET 405; a key taken back is refused; no key in a file" $?

n0=$(wc -l < "$R/kit.log")
for bad in /chat/x%3Bid:1 /chat/5ecec735:x '/chat/a:1;id' /chat/:5; do
  req GET "/api/v1/hosts/s1/agents/ab12$bad"; [ "$RC" = 400 ] || echo "not refused: $bad $RC"
done > "$T/bad.out"
for bad in '{"text":""}' '{"text":"  "}' '{"text":5}' '{}' '[]'; do
  req POST /api/v1/hosts/s1/agents/ab12/say "$bad"; [ "$RC" = 400 ] || echo "not refused: say $bad $RC"
done >> "$T/bad.out"
req POST /api/v1/hosts/s1/agents/ABCD/restart; a=$RC; req POST '/api/v1/hosts/s1/agents/ab1%3B/say' '{"text":"x"}'; b=$RC
req GET /api/v1/hosts/s1/agents/ab12/chat/a/b; c=$RC
big=$(python3 -I -c 'import json; print(json.dumps({"text": "x" * 40001}))'); req POST /api/v1/hosts/s1/agents/ab12/say "$big"; e=$RC
[ ! -s "$T/bad.out" ] && [ "$a$b$c$e" = 400400404400 ] && [ "$(wc -l < "$R/kit.log")" = "$n0" ]
check "agents of a host: a chat's next read that is not CONVERSATION:N, an empty or too long message, an ID that is not one: refused, and nothing runs" $?

# the tasks of a host: the fake kit gives its list as the kit does, and keeps what it gets on its input
R="$T/fake/remote"
python3 -I -c 'import json
rows = [{"id": n, "state": "open", "agent": "", "goal": "task %d " % n + "x" * 40, "source": "", "for": 0} for n in range(6, 106)]
print(json.dumps({"projects": [
    {"project": "demo", "run": "dev", "done": 2, "tasks": [
        {"id": 3, "state": "asked", "agent": "dev", "goal": "the menu", "source": "acme/web#12", "for": 120, "asked": "Red or blue?"},
        {"id": 4, "state": "weird"}, {"id": "x", "state": "open"}, {"id": True, "state": "open"},
        {"id": 5, "state": "open", "goal": 5, "for": -1, "asked": "not shown"}] + rows, "more": 340},
    {"project": "bad name", "tasks": []}, "junk", {"project": "empty", "more": "many"}], "more": 2}))' > "$T/tasks.json"
cp "$T/tasks.json" "$R/tasks.json"
req GET /api/v1/hosts/s1/tasks; a=$RC
got=$(jq_ "(d['kit'], d['lists'], [(p['project'], p['run'], p['done'], len(p['tasks'])) for p in d['projects']], d['projects'][0]['tasks'][:2])")
more=$(jq_ "(d['more'], [p['more'] for p in d['projects']])")
[ "$a" = 200 ] && [ "$more" = "(2, [340, 0])" ] && [ "$(wc -c < "$R/tasks.json")" -gt 5000 ] && [ "$got" = "(True, True, [('demo', 'dev', 2, 102), ('empty', '', 0, 0)], [{'id': 3, 'state': 'asked', 'agent': 'dev', 'goal': 'the menu', 'source': 'acme/web#12', 'for': 120, 'asked': 'Red or blue?'}, {'id': 5, 'state': 'open', 'agent': '', 'goal': '', 'source': '', 'for': 0}])" ]
check "tasks of a host: the kit's list is read whole, with how many tasks and projects the kit left out of it, and only what has the kit's form is shown" $?

python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2]); import agents
from kit import tasks
assert tasks.LIST_MAX + 50000 <= agents.TASKS_TAIL, (tasks.LIST_MAX, agents.TASKS_TAIL)' "$REPO/centre" "$REPO"
check "tasks of a host: the centre reads more of a list than the kit ever writes, so a long list is not cut on its way" $?

n0=$(wc -l < "$R/kit.log")
words='Fix it; $(touch pwned) `touch pwned` '"'"'q'"'"' "d" \ %s && touch pwned
второй ряд'
J() { python3 -I -c 'import json, sys
print(json.dumps(dict({"project": sys.argv[1], sys.argv[2]: sys.argv[3]}, **({"id": int(sys.argv[4])} if len(sys.argv) > 4 else {}))))' "$@"; }
req POST /api/v1/hosts/s1/tasks "$(J demo goal "$words")"; a=$RC; ret=$(jq_ "(d['return'], d['output'])"); one=$(cat "$R/said.txt")
req POST /api/v1/hosts/s1/tasks/answer "$(J demo text "$words" 3)"; b=$RC; two=$(cat "$R/said.txt")
req POST /api/v1/hosts/s1/tasks/answer "$(J demo text no 9)"; c=$RC; said=$(jq_ "(d['return'], d['said'])")
req POST /api/v1/hosts/s1/tasks/run '{"project":"demo","agent":"dev"}'; e=$RC
req POST /api/v1/hosts/s1/tasks/run '{"project":"demo"}'; f=$RC
[ "$a$b$c$e$f" = 200200200200200 ] && [ "$ret" = "(0, '7\n')" ] && [ "$one" = "$words" ] && [ "$two" = "$words" ] \
  && [ "$said" = "(1, 'kit task: task 9 is done; only a task that asked is answered')" ] && [ ! -e "$R/pwned" ] && [ ! -e pwned ] \
  && [ "$(tail -n +$((n0+1)) "$R/kit.log")" = "task add demo -
task answer demo 3 -
task answer demo 9 -
task run demo dev
task run demo --off" ]
check "tasks of a host: a task added and a task answered with the very text typed, which no shell reads; the open tasks given one after another, and no more; a kit that says no is told with its words" $?

# one task: its file shown, the task given to an agent, the task dropped
n0=$(wc -l < "$R/kit.log")
req GET /api/v1/hosts/s1/tasks/demo/3; a=$RC; file=$(jq_ "(d['return'], d['output'], d['cut'])")
req GET /api/v1/hosts/s1/tasks/demo/9; b=$RC; said=$(jq_ "(d['return'], d['said'])")
touch "$R/long-task"; req GET /api/v1/hosts/s1/tasks/demo/3; c=$RC; long=$(jq_ "(len(d['output']), d['cut'], d['output'][-8:])"); rm "$R/long-task"
req POST /api/v1/hosts/s1/tasks/give '{"project":"demo","id":5,"agent":"dev"}'; e=$RC; gave=$(jq_ "(d['return'], d['output'])")
req POST /api/v1/hosts/s1/tasks/give '{"project":"demo","id":5,"agent":"nobody"}'; f=$RC; no=$(jq_ "(d['return'], d['said'])")
req POST /api/v1/hosts/s1/tasks/drop '{"project":"demo","id":5}'; g=$RC; gone=$(jq_ "(d['return'], d['output'])")
[ "$a$b$c$e$f$g" = 200200200200200200 ] && [ "$file" = "(0, '---\\nid: 3\\nstate: open\\n---\\n## Goal\\n\\nthe menu\\n', False)" ] \
  && [ "$said" = "(1, 'kit task: no task 9 in demo')" ] && [ "$long" = "(60000, True, 'its end\\n')" ] \
  && [ "$gave" = "(0, 'task 5 given to dev\\n')" ] && [ "$no" = "(2, 'kit start: no agent of that name')" ] \
  && [ "$gone" = "(0, 'task 5: open -> dropped\\n')" ] && [ "$(tail -n +$((n0+1)) "$R/kit.log")" = "task show demo 3
task show demo 9
task show demo 3
task give demo 5 dev
task give demo 5 nobody
task drop demo 5" ]
check "tasks of a host: a task's file is shown, its end when it is too long for the page; one task is given to an agent; one is dropped; a kit that says no is told with its words" $?

n0=$(wc -l < "$R/kit.log")
{ for bad in '{"project":"demo","id":5}' '{"project":"demo","id":5,"agent":"dev; id"}' '{"project":"demo","id":5,"agent":"Dev"}' '{"project":"demo","id":"5","agent":"dev"}' \
    '{"project":"demo","id":0,"agent":"dev"}' '{"project":"demo","id":-1,"agent":"dev"}' '{"project":"demo","id":true,"agent":"dev"}' \
    '{"project":"../x","id":5,"agent":"dev"}' '{"id":5,"agent":"dev"}' '{"project":"demo","id":5,"agent":"--new"}' '[]'; do
    req POST /api/v1/hosts/s1/tasks/give "$bad"; [ "$RC" = 400 ] || echo "not refused: give $bad"
  done
  for bad in '{"project":"demo"}' '{"project":"demo","id":"5; id"}' '{"project":"demo","id":0}' '{"project":"a b","id":5}' '{"project":"demo","id":5.5}' \
    '{"project":"demo","id":1000000000}'; do
    req POST /api/v1/hosts/s1/tasks/drop "$bad"; [ "$RC" = 400 ] || echo "not refused: drop $bad"
  done
  for bad in 'de%20mo/3' '..%2Fx/3' '-x/3' 'demo/0' '%24%28id%29/3'; do
    req GET "/api/v1/hosts/s1/tasks/$bad"; [ "$RC" = 400 ] || echo "not refused: show $bad ($RC)"
  done
  for bad in 'demo/3%3Bid' 'demo/x' 'demo/1234567890' 'demo/3/4'; do
    req GET "/api/v1/hosts/s1/tasks/$bad"; [ "$RC" = 404 ] || echo "a route: show $bad ($RC)"
  done; } > "$T/bad.out"
req GET /api/v1/hosts/h1/tasks/demo/3; a=$RC; req POST /api/v1/hosts/none/tasks/drop '{"project":"demo","id":5}'; b=$RC
[ ! -s "$T/bad.out" ] && [ "$a$b" = 400404 ] && [ "$(wc -l < "$R/kit.log")" = "$n0" ]
check "tasks of a host: a project, a task's number or an agent that is not one is refused and nothing runs; a host with no access and an unknown host have no task" $?

# tasks kept elsewhere: the label and the file's path are the owner's words, and go as one word each that no shell reads
lab='it'"'"'s; $(touch pwned) `touch pwned` \ %s'
Jw() { python3 -I -c 'import json, sys
print(json.dumps(dict(zip(sys.argv[1::2], sys.argv[2::2]))))' "$@"; }
req POST /api/v1/hosts/s1/tasks/issues "$(Jw project demo repo acme/web label "$lab")"; a=$RC; ret=$(jq_ "(d['return'], d['output'])"); one=$(cat "$R/import.words")
req POST /api/v1/hosts/s1/tasks/issues '{"project":"demo"}'; b=$RC; two=$(cat "$R/import.words")
req POST /api/v1/hosts/s1/tasks/issues '{"project":"demo","repo":"acme/open"}'; c=$RC; said=$(jq_ "(d['return'], d['said'])")
req POST /api/v1/hosts/s1/tasks/boxes "$(Jw project demo file ' notes/my "q" list; $(touch pwned) `id`.md ')"; e=$RC; four=$(cat "$R/import.words")
[ "$a$b$c$e" = 200200200200 ] && [ "$ret" = "(0, '2 tasks added (4 to 5)\n')" ] && [ ! -e "$R/pwned" ] && [ ! -e pwned ] \
  && [ "$one" = "task
import
demo
--issues
acme/web
--label
$lab" ] && [ "$two" = "task
import
demo
--issues" ] && [ "$said" = "(1, 'kit task: acme/open is public: anyone can open an issue there')" ] && [ "$four" = 'task
import
demo
notes/my "q" list; $(touch pwned) `id`.md' ]
check "tasks of a host: the open issues of a repository and the unticked boxes of a file are taken by the kit there; a label and a path go as typed, one word each, and no shell reads them; a kit that refuses is told with its words" $?

n0=$(wc -l < "$R/kit.log")
{ for bad in '{"project":"demo","repo":"acme"}' '{"project":"demo","repo":"acme/web; id"}' '{"project":"demo","repo":5}' '{"project":"a b"}' '{"repo":"acme/web"}' \
    '{"project":"demo","label":"two\nlines"}' '{"project":"demo","label":5}' '{"project":"demo","label":" "}' '{"project":"demo","label":null}' \
    '{"project":"demo","label":","}' '{"project":"demo","label":"a,b"}' '{"project":"demo","label":"\"\""}' '{"project":"demo","label":" , "}' \
    "$(Jw project demo label "$(printf 'x%.0s' $(seq 51))")" '{"project":"demo","repo":"-R/x"}'; do
    req POST /api/v1/hosts/s1/tasks/issues "$bad"; [ "$RC" = 400 ] || echo "not refused: ${bad:0:80}"
  done
  for bad in '{"project":"demo"}' '{"project":"demo","file":""}' '{"project":"demo","file":"--issues"}' '{"project":"demo","file":" -x.md"}' '{"project":"demo","file":"a\nb"}' \
    '{"project":"../x","file":"a.md"}' '{"project":"demo","file":5}' "$(Jw project demo file "$(printf 'x%.0s' $(seq 251))")"; do
    req POST /api/v1/hosts/s1/tasks/boxes "$bad"; [ "$RC" = 400 ] || echo "not refused: ${bad:0:80}"
  done; } > "$T/bad.out"
[ ! -s "$T/bad.out" ] && [ "$(wc -l < "$R/kit.log")" = "$n0" ]
check "tasks of a host: a repository that is not OWNER/NAME, a label or a path of two lines or too long, a label that gh would read as a list (a comma, a double quote), a path that is an option: refused, and nothing is sent" $?

n0=$(wc -l < "$R/kit.log")
{ for bad in '{"project":"a b","goal":"g"}' '{"project":"../x","goal":"g"}' '{"project":"demo","goal":" "}' '{"project":"demo","goal":5}' '{"project":"demo"}' '{"project":"a/b","goal":"g"}'; do
    req POST /api/v1/hosts/s1/tasks "$bad"; [ "$RC" = 400 ] || echo "not refused: $bad"
  done
  for bad in '{"project":"demo","id":"3","text":"t"}' '{"project":"demo","id":0,"text":"t"}' '{"project":"demo","id":-1,"text":"t"}' '{"project":"demo","id":true,"text":"t"}' \
    '{"project":"demo","id":3.5,"text":"t"}' '{"project":"demo","id":3,"text":""}' '{"project":"demo; id","id":3,"text":"t"}' '{"project":"demo","id":3}' \
    "$(python3 -I -c 'import json; print(json.dumps({"project": "demo", "id": 3, "text": "\u044f" * 20001}))')"; do
    req POST /api/v1/hosts/s1/tasks/answer "$bad"; [ "$RC" = 400 ] || echo "not refused: ${bad:0:80}"
  done
  for bad in '{"project":"demo","agent":"dev; id"}' '{"project":"demo","agent":5}' '{"project":"$(id)","agent":"dev"}' '{"agent":"dev"}' '{"project":"demo","agent":"--off"}'; do
    req POST /api/v1/hosts/s1/tasks/run "$bad"; [ "$RC" = 400 ] || echo "not refused: $bad"
  done; } > "$T/bad.out"
req POST /api/v1/hosts/s1/tasks/frob '{"project":"demo"}'; a=$RC; req GET /api/v1/hosts/h1/tasks; b=$RC; req GET /api/v1/hosts/none/tasks; c=$RC
[ ! -s "$T/bad.out" ] && [ "$a$b$c" = 404400404 ] && [ "$(wc -l < "$R/kit.log")" = "$n0" ]
check "tasks of a host: a project, a task's number, a text or an agent that is not in form is refused and nothing runs; a host with no access and an unknown host have no tasks" $?

touch "$R/old-kit"; req GET /api/v1/hosts/s1/tasks; a=$RC; old=$(jq_ "(d['kit'], d['lists'], d['projects'])"); rm "$R/old-kit"
echo "OSError: the disk is full" > "$R/broken-kit"; req GET /api/v1/hosts/s1/tasks; c=$RC; broke=$(jq_ "d['error']")
echo "usage: of the disk is 100%" > "$R/broken-kit"; req GET /api/v1/hosts/s1/tasks; e=$RC; broke2=$(jq_ "d['error']"); rm "$R/broken-kit"
touch "$R/warns-kit"; req GET /api/v1/hosts/s1/tasks; f=$RC; warned=$(jq_ "(d['lists'], len(d['projects']))"); rm "$R/warns-kit"
echo "not a list" > "$R/tasks.json"; req GET /api/v1/hosts/s1/tasks; b=$RC
[ "$a$c$e$f$b" = 200502502200502 ] && [ "$old" = "(True, False, [])" ] && [ "$broke" = "OSError: the disk is full" ] && [ "$broke2" = "usage: of the disk is 100%" ] \
  && [ "$warned" = "(True, 2)" ] && grep -q 'list of tasks is not read' "$T/body"
check "tasks of a host: a kit that prints its usage is said to be older; a kit that broke is told with its last words, also when they begin as a usage does; a warning after the list does not hide it; a list that is not one is said so" $?

# which projects start with the machine (4.14): the kit there says and sets it; the centre keeps nothing of it
python3 -I -c 'import json; print(json.dumps({"projects": [{"project": "demo", "autostart": ["dev", "design"]}, {"project": "web", "autostart": True},
    {"project": "docs", "autostart": False}, {"project": "bad name", "autostart": True}, {"project": "x", "autostart": ["a b"]}, {"project": "y", "autostart": []},
    "junk"], "agents": ["dev", "design", "no way"]}))' > "$R/autostart.json"
n0=$(wc -l < "$R/kit.log")
req GET /api/v1/hosts/s1/autostart; a=$RC; got=$(jq_ "(d['kit'], d['lists'], d['projects'], d['agents'])")
req POST /api/v1/hosts/s1/autostart '{"project":"demo","autostart":["dev","qa"]}'; b=$RC; on=$(jq_ "(d['return'], d['output'])")
req POST /api/v1/hosts/s1/autostart '{"project":"web","autostart":true}'; c=$RC
req POST /api/v1/hosts/s1/autostart '{"project":"web","autostart":false}'; e=$RC
req POST /api/v1/hosts/s1/autostart '{"project":"gone","autostart":true}'; f=$RC; no=$(jq_ "(d['return'], d['said'])")
req POST /api/v1/hosts/s1/autostart/run; g=$RC; ran=$(jq_ "(d['return'], d['output'])")
touch "$R/old-kit"; req GET /api/v1/hosts/s1/autostart; h=$RC; old=$(jq_ "(d['kit'], d['lists'], d['projects'])"); rm "$R/old-kit"
echo "not json" > "$R/autostart.json"; req GET /api/v1/hosts/s1/autostart; i=$RC
[ "$a$b$c$e$f$g$h$i" = 200200200200200200200502 ] \
  && [ "$got" = "(True, True, [{'project': 'demo', 'autostart': ['dev', 'design']}, {'project': 'web', 'autostart': True}, {'project': 'docs', 'autostart': False}], ['dev', 'design'])" ] \
  && [ "$on" = "(0, 'kit autostart: demo dev qa\n')" ] && [ "$no" = "(2, 'kit autostart: no project gone in ~/.config/agent-kit/config.json; kit start gone adds it')" ] \
  && [ "$ran" = "(0, 'kit autostart: demo\nstarted ab12; open it: kit attach ab12\n')" ] && [ "$old" = "(True, False, [])" ] \
  && [ "$(tail -n +$((n0+1)) "$R/kit.log")" = "autostart list --json
autostart on demo dev qa
autostart on web
autostart off web
autostart on gone
autostart
autostart list --json
autostart list --json" ]
check "autostart of a host: the projects that start with the machine are read from the kit there, a project marked with its agents, with its own, and no more, and those marked started now; a kit that says no is told with its words, an older kit is said so, a list that is not one is not read" $?

n0=$(wc -l < "$R/kit.log")
for bad in '{"project":"a b","autostart":true}' '{"project":"demo","autostart":[]}' '{"project":"demo","autostart":["dev","dev"]}' \
  '{"project":"demo","autostart":["dev; id"]}' '{"project":"demo","autostart":["--all"]}' '{"project":"demo","autostart":"dev"}' '{"project":"demo"}' \
  '{"project":"demo","autostart":[1]}' '{"autostart":true}' '{"project":"-x","autostart":true}' '[]'; do
  req POST /api/v1/hosts/s1/autostart "$bad"; [ "$RC" = 400 ] || echo "not refused: $bad ($RC)"
done > "$T/bad.out"
req GET /api/v1/hosts/h1/autostart; a=$RC; req POST /api/v1/hosts/none/autostart/run; b=$RC
[ ! -s "$T/bad.out" ] && [ "$a$b" = 400404 ] && [ "$(wc -l < "$R/kit.log")" = "$n0" ]
check "autostart of a host: a project or an agent that is not a plain name, a list empty or with a name twice, or no autostart at all is refused and nothing runs; a host with no access and an unknown host have none" $?

rm "$K/kit"; req GET /api/v1/hosts/s1/agents; a=$RC; got=$(jq_ "(d['kit'], d['sessions'])")
req POST /api/v1/hosts/s1/agents '{"project":"demo"}'; b=$RC
req GET /api/v1/hosts/s1/tasks; c=$RC; none=$(jq_ "(d['kit'], d['lists'], d['projects'])")
req POST /api/v1/hosts/s1/tasks '{"project":"demo","goal":"g"}'; e=$RC
[ "$a$b$c$e" = 200502200502 ] && [ "$got" = "(False, [])" ] && [ "$none" = "(False, False, [])" ] && grep -q 'install it first' "$T/body"
check "agents of a host: with no kit there the lists say so, and a start and a new task are refused" $?

python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1]); import agents
slow = lambda script, tail=0: {"ok": True, "done": False, "operation": "x"}   # Incus: the command has not ended in the wait
a, b, c = agents.sessions(slow), agents.start(slow, "demo"), agents.stop(slow, "ab12")
assert not a["ok"] and not b["ok"] and not c["ok"] and "may still run" in b["error"], (a, b, c)
for bad in ("demo\n", "de\nmo", "\u0664demo", "demo/", "/demo", ".demo", "a/.b"):
    assert agents.start(slow, bad).get("invalid"), bad
late = lambda script, tail=0: slow(script)
a, b, c, e = agents.tasks(late), agents.add(late, "demo", "g"), agents.answer(late, "demo", 3, "t"), agents.work(late, "demo", "dev")
assert not a["ok"] and not b["ok"] and not c["ok"] and not e["ok"] and "may still run" in c["error"], (a, b, c, e)
for bad in ("demo\n", "\u0664demo", ".demo", "a/b"):
    assert agents.add(late, bad, "g").get("invalid") and agents.answer(late, bad, 3, "t").get("invalid") and agents.work(late, bad, "").get("invalid"), bad
seen = []
agents.answer(lambda script, tail=0: seen.append(script) or slow(script), "demo", 3, "it'"'"'s; $(id)")
assert len(seen) == 1 and "'"'"'" not in seen[0] and "$(id)" not in seen[0], seen' "$REPO/centre"
check "agents: a command that has not ended in the wait is said so, not told as a failure of the kit; a newline, a digit that is not ASCII, a dot first are refused; a text with a quote puts none in the script" $?

# the agents of a machine of Incus: the same scripts, run in the machine as the user agent
touch "$INC/exec"; n0=$(nlog)
req GET /api/v1/hosts/h1/incus/instances/m1/agents; a=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/agents '{"project":"demo","agent":"dev"}'; b=$RC; ret=$(jq_ "d['return']")
req DELETE /api/v1/hosts/h1/incus/instances/m1/agents/ab12; c=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/agents '{"project":"x'"'"'y"}'; e=$RC; rm "$INC/exec"
tail -n +$((n0+1)) "$INC/requests.log" | grep '/1.0/instances/m1/exec' > "$T/exec.log"
[ "$a$b$c$e" = 502200200400 ] && [ "$ret" = 1 ] && [ "$(wc -l < "$T/exec.log")" = 3 ] \
  && sed -n 1p "$T/exec.log" | grep -q "su - agent -c 'cd .* list </dev/null" \
  && sed -n 2p "$T/exec.log" | grep -q 'start demo --agent dev --new' && sed -n 3p "$T/exec.log" | grep -q 'kill ab12'
check "agents of a machine: listed, started and stopped in the machine as the user agent, through the host's Incus; a bad project sends nothing" $?

touch "$INC/exec"; n0=$(nlog)
req POST /api/v1/hosts/h1/incus/instances/m1/agents/ab12/restart; a=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/agents/ab12/say '{"text":"it'"'"'s; $(id)"}'; b=$RC
req GET /api/v1/hosts/h1/incus/instances/m1/agents/ab12/chat/5ecec735-0000:7; c=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/agents/ab1x2/say '{"text":"x"}'; e=$RC; rm "$INC/exec"
tail -n +$((n0+1)) "$INC/requests.log" | grep '/1.0/instances/m1/exec' > "$T/exec.log"
[ "$a$b$c$e" = 200200200400 ] && [ "$(wc -l < "$T/exec.log")" = 3 ] \
  && sed -n 1p "$T/exec.log" | grep -q "su - agent -c 'cd .* restart ab12 </dev/null" \
  && sed -n 2p "$T/exec.log" | grep -qF "printf %s $(printf %s "it's; \$(id)" | base64 -w0) | base64 -d | " \
  && sed -n 2p "$T/exec.log" | grep -q 'say ab12 - 2>&1' && ! grep -q 'id)' "$T/exec.log" \
  && sed -n 3p "$T/exec.log" | grep -q 'chat ab12 --after 5ecec735-0000:7 </dev/null'
check "agents of a machine: a session restarted, a message sent as base64 and the conversation read, in the machine as the user agent; a bad ID sends nothing" $?

# the tasks of a machine of Incus: the same scripts; the command's whole output is read, not its last lines only
touch "$INC/exec"; cp "$T/tasks.json" "$INC/exec-out"; n0=$(nlog)
req GET /api/v1/hosts/h1/incus/instances/m1/tasks; a=$RC; got=$(jq_ "(d['lists'], len(d['projects'][0]['tasks']))")
rm "$INC/exec-out"
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/answer "$(J demo text "$words" 3)"; b=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks '{"project":"demo","goal":"g"}'; c=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/run '{"project":"demo","agent":"dev"}'; e=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/answer '{"project":"de mo","id":3,"text":"t"}'; f=$RC; rm "$INC/exec"
tail -n +$((n0+1)) "$INC/requests.log" | grep '/1.0/instances/m1/exec' > "$T/exec.log"
[ "$a$b$c$e$f" = 200200200200400 ] && [ "$got" = "(True, 102)" ] && [ "$(wc -l < "$T/exec.log")" = 4 ] \
  && sed -n 1p "$T/exec.log" | grep -q "su - agent -c 'cd .* task list --json </dev/null" \
  && sed -n 2p "$T/exec.log" | grep -qF "printf %s $(printf %s "$words" | base64 -w0) | base64 -d | " \
  && sed -n 2p "$T/exec.log" | grep -q 'task answer demo 3 - 2>&1' && ! grep -q 'touch pwned' "$T/exec.log" \
  && sed -n 3p "$T/exec.log" | grep -q 'task add demo - 2>&1' && sed -n 4p "$T/exec.log" | grep -q 'task run demo dev </dev/null'
check "tasks of a machine: listed whole, one answered, one added, the open ones given, in the machine as the user agent; the text goes as base64; a bad project sends nothing" $?

touch "$INC/exec"; n0=$(nlog)
req GET /api/v1/hosts/h1/incus/instances/m1/tasks/demo/3; a=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/give '{"project":"demo","id":3,"agent":"dev"}'; b=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/drop '{"project":"demo","id":3}'; c=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/give '{"project":"demo","id":3,"agent":"x y"}'; e=$RC
req GET /api/v1/hosts/h1/incus/instances/m1/tasks/de%20mo/3; f=$RC; rm "$INC/exec"
tail -n +$((n0+1)) "$INC/requests.log" | grep '/1.0/instances/m1/exec' > "$T/exec.log"
[ "$a$b$c$e$f" = 200200200400400 ] && [ "$(wc -l < "$T/exec.log")" = 3 ] \
  && sed -n 1p "$T/exec.log" | grep -q "su - agent -c 'cd .* task show demo 3 </dev/null" \
  && sed -n 2p "$T/exec.log" | grep -q 'task give demo 3 dev </dev/null' && sed -n 3p "$T/exec.log" | grep -q 'task drop demo 3 </dev/null'
check "tasks of a machine: one shown, one given, one dropped, in the machine as the user agent; a bad agent or project sends nothing" $?

touch "$INC/exec"; n0=$(nlog); pth='it'"'"'s "q" $(touch pwned).md'       # a label cannot hold a double quote, a path can
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/issues "$(Jw project demo repo acme/web label "$lab")"; a=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/boxes "$(Jw project demo file "$pth")"; b=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/tasks/issues '{"project":"demo","repo":"acme web"}'; c=$RC; rm "$INC/exec"
tail -n +$((n0+1)) "$INC/requests.log" | grep '/1.0/instances/m1/exec' > "$T/exec.log"
[ "$a$b$c" = 200200400 ] && [ "$(wc -l < "$T/exec.log")" = 2 ] && ! grep -q 'touch pwned' "$T/exec.log" \
  && sed -n 1p "$T/exec.log" | grep -qF 'task import demo --issues acme/web --label \\\"$(printf %s '"$(printf %s "$lab" | base64 -w0)"' | base64 -d)\\\" </dev/null 2>&1' \
  && sed -n 2p "$T/exec.log" | grep -qF 'task import demo \\\"$(printf %s '"$(printf %s "$pth" | base64 -w0)"' | base64 -d)\\\" </dev/null 2>&1'
check "tasks of a machine: issues and boxes are taken in the machine as the user agent; a label or a path with a quote goes as base64, so the script holds no word of the owner" $?

touch "$INC/exec"; n0=$(nlog)
req POST /api/v1/hosts/h1/incus/instances/m1/autostart '{"project":"demo","autostart":["dev"]}'; a=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/autostart/run; b=$RC
req GET /api/v1/hosts/h1/incus/instances/m1/autostart; c=$RC
req POST /api/v1/hosts/h1/incus/instances/m1/autostart '{"project":"demo","autostart":["x y"]}'; e=$RC; rm "$INC/exec"
tail -n +$((n0+1)) "$INC/requests.log" | grep '/1.0/instances/m1/exec' > "$T/exec.log"
[ "$a$b$e" = 200200400 ] && [ "$(wc -l < "$T/exec.log")" = 3 ] \
  && sed -n 1p "$T/exec.log" | grep -q "su - agent -c 'cd .* autostart on demo dev </dev/null" \
  && sed -n 2p "$T/exec.log" | grep -q " autostart </dev/null" && sed -n 3p "$T/exec.log" | grep -q " autostart list --json </dev/null"
check "autostart of a machine: set, run and read in the machine as the user agent; a bad agent sends nothing" $?

req DELETE /api/v1/hosts/h1; a=$RC; req DELETE /api/v1/hosts/s1; req DELETE /api/v1/hosts/h0
req GET /api/v1/hosts; b=$RC; left=$(jq_ "d['hosts']")
req DELETE /api/v1/hosts/h1; c=$RC
[ "$a$b$c" = 200200404 ] && [ "$left" = "[]" ] && [ -f "$HF/client.key" ] && ! grep -q '"DELETE"' "$REPO/centre/incus.py"
check "hosts remove: the host leaves the list, its certificate files stay; the Incus client has no DELETE" $?

echo "passed $PASS, failed $FAIL"; [ "$FAIL" = 0 ]
