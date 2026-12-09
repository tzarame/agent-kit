"""mcp.py - the centre's MCP server (panel-orchestrator, design R1 to R11): one JSON-RPC message per POST at /mcp,
answered by one JSON body; the tools are the page's actions, each calling the function of agents.py the page's
route calls, which runs the kit's own command on the host. A key of store.py gives a level and may limit the
projects; a session that names itself by a header is not let stop, restart or write to a session with its own ID,
on any host (a guard against a mistake, not a wall: R6); each change and each refusal of a known key is a line of mcp.log, and the refusals
before a key is known are counted, a line a minute for each address. Standard library only."""
import json, os, re, threading, time

import agents, store

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")   # the protocol's versions taken, the newest first
SESSION_HEADER = "X-Agent-Kit-Session"
LOG, LOG_MAX = "mcp.log", 1 << 20    # the log in the centre's folder, moved to mcp.log.1 above 1 MiB
LOG_FIELDS = ("key", "tool", "host", "machine", "session", "project", "bytes", "exit", "why", "from", "count", "reasons")
MINUTE = 60                          # the refusals before a key are counted over it,
COUNTED_MOST = 256                   # for so many addresses one by one; the others together, as "others"
READ_LAST, READ_MOST = 10, 50        # messages a read gives: by default, at most
READ_CHARS = 60000                   # characters of the messages of one read: the oldest are left out above it
OUTPUT_CHARS = 4000                  # characters of a command's output in an answer: its end
WHY_MOST = 300
INSTRUCTIONS = ("The agent kit's control centre: the hosts it reaches, the kit's sessions on each (tmux sessions of "
                "Claude Code, by a four-character ID) and the projects' tasks. A host of Incus holds machines: name "
                "the machine too. A message is typed into a session only when it is idle. What this key may do is "
                "the list of tools; a session does not stop, restart or write to a session with its own ID.")

HOST = {"host": {"type": "string", "description": "a host's name, as the tool hosts lists it"},
        "machine": {"type": "string", "description": "a machine of a host of Incus; leave out for the host itself"}}
SESSION = {"session": {"type": "string", "description": "the session's ID of four letters and digits"}}
PROJECT = {"project": {"type": "string", "description": "the project's name, as the tasks list it"}}
TASK_ID = {"id": {"type": "integer", "description": "the task's number in its project"}}

# name: (level, what it does, its arguments, the required ones)
TOOLS = {
    "hosts": ("read", "The centre's hosts, and the machines of each host of Incus with their state.", {}, ()),
    "sessions": ("read", "The kit's sessions on a host: each its ID and project (kit list).", HOST, ("host",)),
    "read": ("read", "A session's last messages and its state (kit chat). Give after from the last read to get "
             "only what is new.", dict(HOST, **SESSION, last={"type": "integer", "description": "how many of the "
             "newest messages, 1 to %d; %d when left out" % (READ_MOST, READ_LAST)}, after={"type": "string",
             "description": "the after of the last read"}), ("host", "session")),
    "tasks": ("read", "The tasks of the projects of a host, by state (kit task list).", HOST, ("host",)),
    "task": ("read", "One task's file: its goal, its state, what the session answered (kit task show).",
             dict(HOST, **PROJECT, **TASK_ID), ("host", "project", "id")),
    "say": ("manage", "A message typed into a session as its user's, only when the session is idle; else nothing "
            "is typed and the answer says it is busy (kit say).", dict(HOST, **SESSION, text={"type": "string"}),
            ("host", "session", "text")),
    "task_add": ("manage", "A new open task of a project (kit task add).",
                 dict(HOST, **PROJECT, goal={"type": "string", "description": "what is to be done"}),
                 ("host", "project", "goal")),
    "task_answer": ("manage", "The answer to a task that asked; it goes on in its session (kit task answer).",
                    dict(HOST, **PROJECT, **TASK_ID, text={"type": "string"}), ("host", "project", "id", "text")),
    "start": ("manage", "A new session of a project of the host's config, of the project's agent or the one named "
              "(kit start --new --known).",
              dict(HOST, project={"type": "string", "description": "a project's name in the host's config"},
                   agent={"type": "string", "description": "an agent of the kit; the project's own when left out"}),
              ("host", "project")),
    "stop": ("manage", "A session stopped; its conversation stays (kit kill).", dict(HOST, **SESSION),
             ("host", "session")),
    "restart": ("manage", "A session started anew with its conversation; work in progress is cut (kit restart).",
                dict(HOST, **SESSION), ("host", "session")),
    "task_give": ("manage", "An open or failed task given to an agent: a new session works it (kit task give).",
                  dict(HOST, **PROJECT, **TASK_ID, agent={"type": "string"}), ("host", "project", "id", "agent")),
    "task_run": ("manage", "A project's open tasks given one after another to an agent; agent \"\" stops after the "
                 "one at work (kit task run).", dict(HOST, **PROJECT, agent={"type": "string"}),
                 ("host", "project", "agent")),
    "task_drop": ("manage", "A task dropped; its file stays (kit task drop).", dict(HOST, **PROJECT, **TASK_ID),
                  ("host", "project", "id")),
}
CHANGES = ("say", "task_add", "task_answer", "start", "stop", "restart", "task_give", "task_run", "task_drop")
ON_ITSELF = {"say": "send a message to", "stop": "stop", "restart": "restart"}   # what a session may not do to itself (R6)
ID_RE = re.compile(r"[a-z0-9]{4}")
NUMBER_RE = re.compile(r"[0-9]{1,9}")


class Refused(Exception):
    """a call the server does not run, with the words the client gets"""


def rank(level):
    return store.MCP_LEVELS.index(level)


def tools_of(key):
    """the tools a key's level lists: those of its level and below"""
    out = []
    for name, (level, text, args, required) in TOOLS.items():
        if rank(level) <= rank(key["level"]):
            out.append({"name": name, "description": text,
                        "inputSchema": {"type": "object", "properties": args, "required": list(required)}})
    return out


def self_of(headers):
    """the session a call names in SESSION_HEADER: "" for none, the ID, or None when the header is not an ID (a
    variable not filled, for one): then nothing is done to any session, the safe side"""
    said = (headers.get(SESSION_HEADER) or "").strip()
    if not said:
        return ""
    return said if ID_RE.fullmatch(said) else None


def bearer(headers):
    auth = headers.get("Authorization") or ""
    return auth[len("Bearer "):].strip() if auth.startswith("Bearer ") else ""


def rpc_error(mid, code, text):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}


def _cut(text, most):
    text = text if isinstance(text, str) else ""
    return text if len(text) <= most else "..." + text[-most:]


class Server:
    """centre: what the tools reach through: mcp_hosts() -> the hosts for the tool hosts, and mcp_reach(host,
    machine) -> (run, None) or (None, the refusal's words), run as agents.py takes it"""

    def __init__(self, folder, keys, centre, version):
        self.folder, self.keys, self.centre, self.version = folder, keys, centre, version
        self.lock = threading.Lock()
        self.counted, self.count_lock = {}, threading.Lock()   # (address, reason) -> refusals of this minute
        self.addresses = set()                                  # the addresses counted one by one this minute

    # the key

    def key_of(self, headers):
        """the record of the call's key, or None"""
        try:
            return self.keys.mcp_key(bearer(headers))
        except (OSError, ValueError):
            return None

    # the log

    def log(self, key, tool, result, **fields):
        """one line of JSON: the time, the key's name and the tool when known, the fields given, the result"""
        given = dict(fields, key=key, tool=tool)
        line = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        line.update((k, given[k]) for k in LOG_FIELDS if given.get(k) not in (None, ""))
        line["result"] = result
        path = os.path.join(self.folder, LOG)
        with self.lock:
            try:
                os.makedirs(self.folder, mode=0o700, exist_ok=True)
                if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
                    os.replace(path, path + ".1")
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(fd, "a", encoding="utf-8") as f:
                    f.write(json.dumps(line, ensure_ascii=False) + "\n")
            except OSError:
                pass   # a log that cannot be written stops no call

    def refused_before_key(self, address, reason):
        """a call refused before a key is known: counted, and written as one line for each address when its minute
        ends (a timer), so a caller with no key cannot push the keys' lines out of the log"""
        with self.count_lock:
            first = not self.counted
            if address not in self.addresses and len(self.addresses) >= COUNTED_MOST:
                address = "others"
            else:
                self.addresses.add(address)
            self.counted[(address, reason)] = self.counted.get((address, reason), 0) + 1
        if first:
            timer = threading.Timer(MINUTE, self.flush)
            timer.daemon = True
            timer.start()

    def flush(self):
        with self.count_lock:
            counted, self.counted, self.addresses = self.counted, {}, set()
        by_address = {}
        for (address, reason), n in counted.items():
            by_address.setdefault(address, {})[reason] = n
        for address, reasons in sorted(by_address.items()):
            self.log("", "", "refused", **{"from": address, "count": sum(reasons.values()), "reasons": reasons})

    # the protocol

    def post(self, raw, key, headers):
        """one POST's body -> (status, the answer, or None for 202 with no body)"""
        version = headers.get("MCP-Protocol-Version")
        if version is not None and version not in VERSIONS:
            return 400, rpc_error(None, -32600, "MCP-Protocol-Version: one of %s" % ", ".join(VERSIONS))
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):   # RecursionError: JSON nested too deep
            return 400, rpc_error(None, -32700, "the body is not JSON")
        if isinstance(msg, list):
            return 400, rpc_error(None, -32600, "one message to a call: no batch")
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return 400, rpc_error(None, -32600, "not a JSON-RPC 2.0 message")
        if "method" not in msg or "id" not in msg:   # a notification, or an answer to a request: none is sent
            return 202, None
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params")
        if isinstance(mid, bool) or not isinstance(mid, (str, int)):   # MCP: a request's id is a string or an integer
            return 400, rpc_error(None, -32600, "a request's id is a string or an integer")
        params = params if isinstance(params, dict) else {}
        if method == "initialize":
            asked = params.get("protocolVersion")
            return 200, {"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "agent-kit-centre", "version": self.version},
                "instructions": INSTRUCTIONS}}
        if method == "ping":
            return 200, {"jsonrpc": "2.0", "id": mid, "result": {}}
        if method == "tools/list":
            return 200, {"jsonrpc": "2.0", "id": mid, "result": {"tools": tools_of(key)}}
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments")
            if name not in TOOLS:
                return 200, rpc_error(mid, -32602, "no tool of that name")
            return 200, {"jsonrpc": "2.0", "id": mid, "result": self.call(name, args if isinstance(args, dict) else {},
                                                                          key, self_of(headers))}
        return 200, rpc_error(mid, -32601, "no method of that name")

    # a tool

    def call(self, name, args, key, me):
        """a tool's answer: {"content": [text], "isError"}, with the call logged when it changes something or is
        refused"""
        level = TOOLS[name][0]
        fields = {"host": args.get("host") if isinstance(args.get("host"), str) else None,
                  "machine": args.get("machine") if isinstance(args.get("machine"), str) else None,
                  "session": args.get("session") if isinstance(args.get("session"), str) else None,
                  "project": args.get("project") if isinstance(args.get("project"), str) else None}
        for field in ("text", "goal"):
            if isinstance(args.get(field), str):
                fields["bytes"] = len(args[field].encode("utf-8", "replace"))
        try:
            if rank(level) > rank(key["level"]):
                raise Refused("refused: the key %s is of the level %s; %s needs %s. Ask the owner"
                              % (key["name"], key["level"], name, level))
            if name in ON_ITSELF and me is None:
                raise Refused("refused: the header %s is not a session's ID, so no session is changed by this call"
                              % SESSION_HEADER)
            if name in ON_ITSELF and me and args.get("session") == me:   # the header names no host: on any host
                raise Refused("refused: a session does not %s a session with your own ID, on any host. Ask the owner"
                              % ON_ITSELF[name])
            got = self._run(name, args, key)
        except Refused as e:
            self.log(key["name"], name, "refused", why=str(e)[:WHY_MOST], **fields)
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        failed = not got.get("ok") or got.get("return") not in (None, 0)
        if got.get("invalid"):   # the page's own refusal of an input: nothing ran
            self.log(key["name"], name, "refused", why=str(got.get("error", ""))[:WHY_MOST], **fields)
        elif name in CHANGES:
            self.log(key["name"], name, "failed" if failed else "done",
                     exit=got.get("return") if isinstance(got.get("return"), int) else None, **fields)
        answer = {k: v for k, v in got.items() if k not in ("ok", "invalid")}
        return {"content": [{"type": "text", "text": json.dumps(answer, ensure_ascii=False)}], "isError": failed}

    def _run(self, name, args, key):
        if name == "hosts":
            return {"ok": True, "hosts": self.centre.mcp_hosts()}
        run, no = self.centre.mcp_reach(args.get("host"), args.get("machine") or "")
        if no:
            raise Refused(no)
        mine = key["projects"]
        if name == "sessions":
            got = agents.sessions(run)
            if got["ok"] and mine:
                got["sessions"] = [s for s in got["sessions"] if s["project"] in mine]
                got["ended"] = [s for s in got["ended"] if s["project"] in mine]   # the ended ones as the running
            return got
        if name == "tasks":
            got = agents.tasks(run)
            if got["ok"] and mine:
                got["projects"] = [p for p in got["projects"] if p["project"] in mine]
            return got
        if name in ("read", "say", "stop", "restart"):
            sid = args.get("session")
            if mine:
                self._of_mine(run, sid, mine)
            if name == "read":
                return self._read(run, sid, args)
            if name == "say":
                return self._said(agents.say(run, sid, args.get("text")))
            return _short(getattr(agents, name)(run, sid))
        project = args.get("project")
        if mine and project not in mine:
            raise Refused("refused: the key %s is for the projects %s only" % (key["name"], ", ".join(mine)))
        tid = _number(args.get("id"))
        if name == "start":
            return _short(agents.start(run, project, _text(args.get("agent")), known=True))
        if name == "task":
            got = agents.show(run, project, tid)
            if got.get("ok"):
                got["output"] = _cut(got.get("output"), agents.SHOW_TAIL)
            return got
        if name == "task_add":
            return _short(agents.add(run, project, args.get("goal")))
        if name == "task_answer":
            return _short(agents.answer(run, project, tid, args.get("text")))
        if name == "task_give":
            return _short(agents.give(run, project, tid, args.get("agent")))
        if name == "task_run":
            return _short(agents.work(run, project, _text(args.get("agent"))))
        return _short(agents.drop(run, project, tid))

    def _of_mine(self, run, sid, mine):
        """a key limited to projects acts only on a session of one of them: the host's list says its project"""
        got = agents.sessions(run)
        if not got["ok"]:
            raise Refused("the sessions of the host are not read: %s" % got.get("error", ""))
        if not any(s["id"] == sid and s["project"] in mine for s in got["sessions"]):
            raise Refused("refused: %s is not a session of this key's projects (%s)" % (sid, ", ".join(mine)))

    def _read(self, run, sid, args):
        last = _number(args.get("last"))
        last = READ_LAST if last is None else max(1, min(READ_MOST, last))
        got = agents.chat(run, sid, _text(args.get("after")))
        if not got.get("ok") or got.get("return") != 0:
            return _short(got)
        messages = [{k: v for k, v in m.items() if k in ("who", "time", "text") or (k == "tools" and v)
                     or (k == "cut" and v) or (k == "pictures" and v)} for m in got["messages"][-last:]]
        left = len(got["messages"]) - len(messages)
        while messages and len(json.dumps(messages, ensure_ascii=False)) > READ_CHARS:
            messages.pop(0)
            left += 1
        out = {"ok": True, "return": 0, "state": got.get("state"), "messages": messages,
               "older": left + got.get("more", 0)}
        if got.get("conversation"):
            out["after"] = "%s:%d" % (got["conversation"], got.get("next", 0))
        return out

    def _said(self, got):
        got = _short(got)
        if got.get("ok") and got.get("return") == 0:
            got["began"] = "its turn began" in got.get("output", "")
        elif got.get("ok") and got.get("return") == agents.NOT_IDLE:
            got["busy"] = True
        return got


def _short(got):
    """a command's answer with the end of its output only"""
    if got.get("ok") and "output" in got:
        got = dict(got, output=_cut(got["output"], OUTPUT_CHARS))
    return got


def _number(v):
    """a whole number given as one, or as its digits (a model writes "3" as often as 3); None otherwise"""
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    if isinstance(v, str) and NUMBER_RE.fullmatch(v):
        return int(v)
    return None


def _text(v):
    return v if isinstance(v, str) else ""
