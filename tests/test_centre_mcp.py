"""test_centre_mcp.py - the centre's MCP server (panel-orchestrator, spec panel-mcp; design R3 to R11): the protocol,
the tools over a fake host whose kit answers as the kit does, the levels, a key's projects, the guard of a session
on itself, the log, the keys of the store and the command centre.py mcp-key. The route /mcp of a real centre is in
tests/centre.test.sh.
    python3 -m unittest discover -s tests"""
import base64, io as textio, json, os, re, stat, sys, tempfile, unittest

from kit.io import ROOT

sys.path.insert(0, os.path.join(ROOT, "centre"))
import agents, centre, mcp, store   # noqa: E402

CHAT = "\n".join([json.dumps({"at": 10 * n, "who": "you" if n % 2 else "agent", "text": "message %d" % n,
                              "tools": ["Bash: ls"] if n == 3 else [], "pictures": 0, "cut": False, "time": "12:0%d" % n})
                  for n in range(1, 6)] + [json.dumps({"session": "ab12", "conversation": "5ecec735-0000",
                                                       "state": "idle", "next": 512, "more": 0, "count": 5})]) + "\n"
TASKS = json.dumps({"projects": [{"project": p, "run": "", "done": 0, "more": 0,
                                  "tasks": [{"id": 1, "state": "open", "agent": "", "goal": "the menu of " + p,
                                             "source": "", "for": 5}]} for p in ("web", "api")], "more": 0})


class Host:
    """a host's kit as the centre's scripts see it: each script run is kept; the answer is by the kit's command"""

    def __init__(self):
        self.scripts, self.answers = [], {}

    def run(self, script, tail=None):
        self.scripts.append(script)
        for word, answer in self.answers.items():
            if word in script:
                return dict({"ok": True, "return": 0, "output": ""}, **answer)
        if " list " in script and " task " not in script:
            return {"ok": True, "return": 0, "output": "ID     PROJECT\nab12   web\ncd34   api\nopen one: kit attach ID\n"}
        if " chat " in script:
            return {"ok": True, "return": 0, "output": CHAT}
        if " task list " in script:
            return {"ok": True, "return": 0, "output": TASKS + "\n"}
        if " say " in script:
            return {"ok": True, "return": 0, "output": "sent to ab12; its turn began\n"}
        return {"ok": True, "return": 0, "output": "done\n"}

    def said(self, script):
        """the text a script gives the kit through base64"""
        found = re.search(r"printf %s (\S+) \| base64 -d", script)
        return base64.b64decode(found.group(1)).decode() if found else None


class Centre:
    def __init__(self):
        self.host, self.asked = Host(), []

    def mcp_hosts(self):
        return [{"name": "h1", "reached": True, "incus": False},
                {"name": "lab", "reached": False, "incus": True, "machines": [{"name": "box", "status": "Running"}]}]

    def mcp_reach(self, host, machine):
        self.asked.append((host, machine))
        if host not in ("h1", "lab"):
            return None, "no such host: the tool hosts lists them"
        if machine and host != "lab":
            return None, "this host holds no machines: leave machine out"
        if machine and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", machine):
            return (lambda script, tail=None: {"ok": False, "invalid": True, "error": "the machine name: letters"}), None
        return self.host.run, None


class Server(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self._t.name, "centre")
        self.keys = store.Store(self.dir)
        self.centre = Centre()
        self.server = mcp.Server(self.dir, self.keys, self.centre, "v-test")
        self.reader = {"name": "watcher", "level": "read", "projects": []}
        self.manager = {"name": "boss", "level": "manage", "projects": []}
        self.web = {"name": "web-only", "level": "manage", "projects": ["web"]}

    def tearDown(self):
        self._t.cleanup()

    def post(self, body, key=None, headers=None):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return self.server.post(raw, key or self.manager, headers or {})

    def call(self, name, key=None, me=None, **args):
        status, got = self.post({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                 "params": {"name": name, "arguments": args}}, key,
                                {} if me is None else {mcp.SESSION_HEADER: me})
        self.assertEqual(status, 200)
        result = got["result"]
        return result["isError"], result["content"][0]["text"]

    def log(self):
        path = os.path.join(self.dir, mcp.LOG)
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def ran(self):
        return self.centre.host.scripts


class TheProtocol(Server):
    def test_initialize_with_each_version(self):
        for version in mcp.VERSIONS + ("2099-01-01", None):
            status, got = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": version, "capabilities": {},
                                                "clientInfo": {"name": "t", "version": "1"}}})
            self.assertEqual(status, 200)
            result = got["result"]
            self.assertEqual(result["protocolVersion"], version if version in mcp.VERSIONS else mcp.VERSIONS[0])
            self.assertEqual(result["capabilities"], {"tools": {"listChanged": False}})
            self.assertEqual(result["serverInfo"], {"name": "agent-kit-centre", "version": "v-test"})
            self.assertEqual(got["id"], 1)

    def test_a_notification_and_an_answer_are_202_with_no_body(self):
        self.assertEqual(self.post({"jsonrpc": "2.0", "method": "notifications/initialized"}), (202, None))
        self.assertEqual(self.post({"jsonrpc": "2.0", "id": 3, "result": {}}), (202, None))

    def test_ping(self):
        self.assertEqual(self.post({"jsonrpc": "2.0", "id": "p", "method": "ping"}), (200, {"jsonrpc": "2.0", "id": "p", "result": {}}))

    def test_what_is_not_a_message(self):
        status, got = self.post(b"{not json")
        self.assertEqual((status, got["error"]["code"]), (400, -32700))
        status, got = self.post(b"\xff\xfe")
        self.assertEqual((status, got["error"]["code"]), (400, -32700))
        status, got = self.post(b"[" * 100000)   # nested too deep for the parser: no thread dies
        self.assertEqual((status, got["error"]["code"]), (400, -32700))
        # a request's id is a string or an integer; "id": null is a request with a bad id, not a notification,
        # which has no id at all (202, in test_a_notification_and_an_answer_are_202_with_no_body)
        for mid in (None, True, 1.5, 1.0, [1], {"a": 1}):
            status, got = self.post({"jsonrpc": "2.0", "id": mid, "method": "ping"})
            self.assertEqual((status, got["error"]["code"], got["id"]), (400, -32600, None), mid)
            self.assertEqual(got["error"]["message"], "a request's id is a string or an integer")
        for mid in (0, 7, "abc", ""):
            self.assertEqual(self.post({"jsonrpc": "2.0", "id": mid, "method": "ping"}),
                             (200, {"jsonrpc": "2.0", "id": mid, "result": {}}), mid)
        self.assertEqual(self.post({"jsonrpc": "2.0", "method": "ping"}), (202, None))
        status, got = self.post([{"jsonrpc": "2.0", "id": 1, "method": "ping"}])
        self.assertEqual((status, got["error"]["code"]), (400, -32600))
        status, got = self.post({"id": 1, "method": "ping"})
        self.assertEqual((status, got["error"]["code"]), (400, -32600))
        status, got = self.post({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
        self.assertEqual((status, got["error"]["code"], got["id"]), (200, -32601, 1))
        status, got = self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "rm"}})
        self.assertEqual((status, got["error"]["code"]), (200, -32602))
        status, got = self.server.post(b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}', self.manager,
                                       {"MCP-Protocol-Version": "1999-01-01"})
        self.assertEqual(status, 400)
        self.assertEqual(self.server.post(b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}', self.manager,
                                          {"MCP-Protocol-Version": "2025-06-18"})[0], 200)
        self.assertEqual(self.ran(), [])

    def test_the_tools_of_each_level(self):
        def names(key):
            return [t["name"] for t in self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, key)[1]["result"]["tools"]]
        self.assertEqual(names(self.reader), ["hosts", "sessions", "read", "tasks", "task"])
        self.assertEqual(sorted(names(self.manager)), sorted(mcp.TOOLS))
        self.assertEqual(len(mcp.TOOLS), 14)
        for tool in self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[1]["result"]["tools"]:
            schema = tool["inputSchema"]
            self.assertEqual(schema["type"], "object")
            self.assertTrue(set(schema["required"]) <= set(schema["properties"]), tool["name"])
            self.assertTrue(tool["description"])


class TheTools(Server):
    def test_hosts_the_same_for_every_key(self):
        answers = [self.call("hosts", key) for key in (self.reader, self.manager, self.web)]
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(answers[0], answers[2])
        self.assertFalse(answers[0][0])
        self.assertEqual(json.loads(answers[0][1])["hosts"][1]["machines"], [{"name": "box", "status": "Running"}])
        self.assertEqual(self.ran(), [])

    def test_the_sessions_as_kit_list_prints_them(self):
        error, text = self.call("sessions", self.reader, host="h1")
        self.assertFalse(error)
        self.assertEqual(json.loads(text), {"kit": True, "ended": [],
                                            "sessions": [{"id": "ab12", "project": "web", "agent": None},
                                                         {"id": "cd34", "project": "api", "agent": None}]})
        self.assertIn('"$HOME/.agent-kit/bin/kit" list', self.ran()[0])

    def test_a_machine_of_incus(self):
        self.assertFalse(self.call("sessions", self.reader, host="lab", machine="box")[0])
        self.assertEqual(self.centre.asked[-1], ("lab", "box"))
        error, text = self.call("sessions", self.reader, host="lab", machine="box;id")
        self.assertTrue(error)
        self.assertEqual(len(self.ran()), 1)

    def test_a_host_the_centre_does_not_have(self):
        error, text = self.call("sessions", self.reader, host="nowhere")
        self.assertTrue(error)
        self.assertEqual(text, "no such host: the tool hosts lists them")
        self.assertNotIn("h1", text)
        self.assertEqual(self.ran(), [])
        self.assertTrue(self.call("sessions", self.reader, host="h1", machine="box")[0])
        self.assertTrue(self.call("sessions", self.reader)[0])

    def test_an_input_the_page_refuses(self):
        for sid in ("ab1", "ABCD", "ab12;", "", 12):
            error, text = self.call("stop", host="h1", session=sid)
            self.assertTrue(error, sid)
            self.assertIn("four letters and digits", text)
        self.assertEqual(self.ran(), [])

    def test_read_the_last_messages(self):
        error, text = self.call("read", self.reader, host="h1", session="ab12", last=2)
        got = json.loads(text)
        self.assertFalse(error)
        self.assertEqual([m["text"] for m in got["messages"]], ["message 4", "message 5"])
        self.assertEqual((got["state"], got["older"], got["after"]), ("idle", 3, "5ecec735-0000:512"))
        self.assertEqual(set(got["messages"][0]), {"who", "time", "text"})
        error, text = self.call("read", self.reader, host="h1", session="ab12", last="4",
                                after="5ecec735-0000:100")
        self.assertEqual(len(json.loads(text)["messages"]), 4)
        self.assertIn(" chat ab12 --after 5ecec735-0000:100 ", self.ran()[-1])
        self.assertEqual(json.loads(self.call("read", self.reader, host="h1", session="ab12")[1])["older"], 0)
        self.assertNotIn("say", "".join(self.ran()))

    def test_a_read_is_cut_to_its_bound(self):
        big = "\n".join(json.dumps({"at": n, "who": "agent", "text": "x" * 9000, "tools": [], "pictures": 0,
                                    "cut": False, "time": ""}) for n in range(12))
        self.centre.host.answers[" chat "] = {"output": big + "\n" + json.dumps({"session": "ab12", "conversation": "c1",
                                                                                 "state": "busy", "next": 9, "more": 0})}
        got = json.loads(self.call("read", self.reader, host="h1", session="ab12", last=12)[1])
        self.assertLessEqual(len(json.dumps(got["messages"])), mcp.READ_CHARS)
        self.assertEqual(len(got["messages"]) + got["older"], 12)

    def test_say_sends_and_says_the_turn_began(self):
        error, text = self.call("say", host="h1", session="cd34", text="go on with the tests")
        got = json.loads(text)
        self.assertFalse(error)
        self.assertEqual((got["return"], got["began"]), (0, True))
        self.assertEqual(self.centre.host.said(self.ran()[-1]), "go on with the tests")
        self.assertIn(" say cd34 -", self.ran()[-1])

    def test_say_to_a_busy_session(self):
        self.centre.host.answers[" say "] = {"return": agents.NOT_IDLE, "output": "kit say: cd34 is not idle: at work, "
                                             "at a question, or a message typed and not sent; nothing was typed\n"}
        error, text = self.call("say", host="h1", session="cd34", text="go on")
        self.assertTrue(error)
        self.assertEqual(json.loads(text)["busy"], True)
        self.assertIn("not idle", json.loads(text)["said"])

    def test_the_turn_not_seen_is_no_error(self):
        self.centre.host.answers[" say "] = {"output": "kit say: Enter was sent, and cd34 was not seen to take the "
                                             "text in 5 seconds: kit chat cd34\nsent to cd34\n"}
        error, text = self.call("say", host="h1", session="cd34", text="go on")
        self.assertFalse(error)
        self.assertIs(json.loads(text)["began"], False)

    def test_start_takes_only_a_project_of_the_config(self):
        error, text = self.call("start", host="h1", project="web", agent="dev")
        self.assertFalse(error)
        self.assertIn(" start web --agent dev --new --known ", self.ran()[-1])
        self.assertNotIn("mkdir", self.ran()[-1])
        for project in ("someone/tool", "../x", "-x"):
            error, text = self.call("start", host="h1", project=project)
            self.assertTrue(error, project)
            self.assertIn("a project of the machine's config", text)
        self.assertEqual(len(self.ran()), 1)

    def test_the_kit_s_refusal_of_a_start_is_the_tool_s_error(self):
        # the centre's side only: the kit's words given back, the call logged as failed. That an older kit refuses
        # --known so (exit 2) is measured in research.md, not here
        for said in ("kit start: no project tool in the config, and --known takes none other: no folder is taken "
                     "as a new project and no repository is cloned", "kit start: unknown option --known"):
            self.centre.host.answers[" start "] = {"return": 2, "output": said + "\n"}
            error, text = self.call("start", host="h1", project="tool")
            self.assertTrue(error)
            self.assertEqual(json.loads(text)["said"], said)
        self.assertEqual([r["result"] for r in self.log()], ["failed", "failed"])

    def test_the_page_start_still_makes_a_folder(self):
        run = self.centre.host.run
        agents.start(run, "fresh")
        self.assertIn('mkdir -p "${AGENT_KIT_ROOT:-$HOME}/fresh"', self.ran()[-1])
        self.assertNotIn("--known", self.ran()[-1])

    def test_stop_and_restart(self):
        self.assertFalse(self.call("stop", host="h1", session="cd34")[0])
        self.assertIn(" kill cd34 ", self.ran()[-1])
        self.assertFalse(self.call("restart", host="h1", session="cd34")[0])
        self.assertIn(" restart cd34 ", self.ran()[-1])

    def test_the_tasks(self):
        got = json.loads(self.call("tasks", self.reader, host="h1")[1])
        self.assertEqual([p["project"] for p in got["projects"]], ["web", "api"])
        self.assertFalse(self.call("task", self.reader, host="h1", project="web", id=1)[0])
        self.assertIn(" task show web 1 ", self.ran()[-1])
        self.assertFalse(self.call("task_add", host="h1", project="web", goal="a menu")[0])
        self.assertEqual(self.centre.host.said(self.ran()[-1]), "a menu")
        self.assertFalse(self.call("task_answer", host="h1", project="web", id="3", text="yes")[0])
        self.assertIn(" task answer web 3 -", self.ran()[-1])
        self.assertFalse(self.call("task_give", host="h1", project="web", id=1, agent="dev")[0])
        self.assertIn(" task give web 1 dev ", self.ran()[-1])
        self.assertFalse(self.call("task_run", host="h1", project="web", agent="")[0])
        self.assertIn(" task run web --off ", self.ran()[-1])
        self.assertFalse(self.call("task_drop", host="h1", project="web", id=1)[0])
        self.assertIn(" task drop web 1 ", self.ran()[-1])
        self.assertTrue(self.call("task_drop", host="h1", project="web", id="one")[0])
        self.assertTrue(self.call("task_drop", host="h1", project="web", id=True)[0])

    def test_a_long_output_is_cut_to_its_end(self):
        self.centre.host.answers[" kill "] = {"output": "x" * 10000 + "the end\n"}
        got = json.loads(self.call("stop", host="h1", session="cd34")[1])
        self.assertLessEqual(len(got["output"]), mcp.OUTPUT_CHARS + 3)
        self.assertTrue(got["output"].endswith("the end\n"))

    def test_no_value_of_a_session_s_environment(self):
        # the kit's list, chat and task print none; the server adds none, and gives the keys of none
        texts = [self.call(name, self.manager, host="h1", session="ab12", project="web", id=1)[1]
                 for name in ("hosts", "sessions", "read", "tasks", "task")]
        self.assertNotIn("akm_", "".join(texts))
        self.assertNotIn("env", "".join(texts))


class TheLevelsAndTheProjects(Server):
    def test_a_read_key_is_refused_each_change(self):
        for name in mcp.CHANGES:
            error, text = self.call(name, self.reader, host="h1", session="cd34", project="web", id=1, text="x",
                                    goal="x", agent="dev")
            self.assertTrue(error, name)
            self.assertIn("is of the level read; %s needs manage" % name, text)
        self.assertEqual(self.ran(), [])
        self.assertEqual({(r["key"], r["result"]) for r in self.log()}, {("watcher", "refused")})
        self.assertEqual(len(self.log()), len(mcp.CHANGES))

    def test_a_session_of_another_project(self):
        for name in ("stop", "restart", "say", "read"):
            error, text = self.call(name, self.web, host="h1", session="cd34", text="go")
            self.assertTrue(error, name)
            self.assertIn("cd34 is not a session of this key's projects (web)", text)
        self.assertTrue(all(" list " in s for s in self.ran()))   # each asked kit list only
        self.assertTrue(self.call("stop", self.web, host="h1", session="zz99")[0])   # not on the host at all
        self.assertFalse(self.call("stop", self.web, host="h1", session="ab12")[0])
        self.assertIn(" kill ab12 ", self.ran()[-1])

    def test_the_lists_of_a_limited_key(self):
        got = json.loads(self.call("sessions", self.web, host="h1")[1])
        self.assertEqual(got["sessions"], [{"id": "ab12", "project": "web", "agent": None}])
        self.assertEqual(got["ended"], [])
        got = json.loads(self.call("tasks", self.web, host="h1")[1])
        self.assertEqual([p["project"] for p in got["projects"]], ["web"])

    def test_the_ended_sessions_of_a_limited_key(self):
        """a key of some projects sees the ended sessions of those alone, as the running ones"""
        ended = [{"id": "ef56", "project": "web", "agent": "dev", "ended": "2026-12-07T10:00:00+00:00", "words": "a"},
                 {"id": "gh78", "project": "api", "agent": "dev", "ended": "2026-12-07T09:00:00+00:00", "words": "b"}]
        self.centre.host.answers[" list --json "] = {"output": json.dumps({
            "running": [{"id": "ab12", "project": "web", "agent": "dev"}, {"id": "cd34", "project": "api"}],
            "ended": ended}) + "\n"}
        got = json.loads(self.call("sessions", self.reader, host="h1")[1])
        self.assertEqual([s["id"] for s in got["ended"]], ["ef56", "gh78"])
        got = json.loads(self.call("sessions", self.web, host="h1")[1])
        self.assertEqual(got["sessions"], [{"id": "ab12", "project": "web", "agent": "dev"}])
        self.assertEqual(got["ended"], [ended[0]])

    def test_a_task_or_a_start_of_another_project(self):
        n = len(self.ran())
        for name in ("start", "task", "task_add", "task_answer", "task_give", "task_run", "task_drop"):
            error, text = self.call(name, self.web, host="h1", project="api", id=1, goal="x", text="x", agent="dev")
            self.assertTrue(error, name)
            self.assertEqual(text, "refused: the key web-only is for the projects web only")
        self.assertEqual(len(self.ran()), n)


class TheGuardOnItself(Server):
    def test_a_session_does_not_stop_restart_or_write_to_itself(self):
        for name in mcp.ON_ITSELF:
            error, text = self.call(name, me="ab12", host="h1", session="ab12", text="go")
            self.assertTrue(error, name)
            self.assertEqual(text, "refused: a session does not %s a session with your own ID, on any host. Ask the "
                                   "owner" % mcp.ON_ITSELF[name])
        self.assertEqual(self.ran(), [])
        self.assertFalse(self.call("read", me="ab12", host="h1", session="ab12")[0])
        self.assertFalse(self.call("restart", me="ab12", host="h1", session="cd34")[0])

    def test_the_same_id_on_another_host(self):
        # the header names no host: refused all the same, the safe side
        error, text = self.call("restart", me="ab12", host="lab", session="ab12")
        self.assertTrue(error)
        self.assertIn("a session with your own ID, on any host", text)
        self.assertEqual(self.ran(), [])

    def test_a_project_s_tasks_and_a_start_are_outside_the_guard(self):
        for name in ("start", "task_add", "task_answer", "task_give", "task_run", "task_drop"):
            error, text = self.call(name, me="ab12", host="h1", project="web", id=1, goal="g", text="t", agent="dev")
            self.assertFalse(error, name)
        self.assertEqual(len(self.ran()), 6)

    def test_no_header_and_an_empty_one(self):
        self.assertFalse(self.call("restart", host="h1", session="ab12")[0])
        self.assertFalse(self.call("restart", me="", host="h1", session="ab12")[0])
        self.assertFalse(self.call("restart", me="  ", host="h1", session="ab12")[0])

    def test_a_header_that_names_another_session(self):
        self.assertFalse(self.call("restart", me="cd34", host="h1", session="ab12")[0])
        self.assertTrue(self.call("restart", me="cd34", host="h1", session="cd34")[0])

    def test_a_header_that_is_not_filled(self):
        for name in mcp.ON_ITSELF:
            error, text = self.call(name, me="${AGENT_KIT_SESSION}", host="h1", session="cd34", text="go")
            self.assertTrue(error)
            self.assertIn("is not a session's ID", text)
        self.assertEqual(self.ran(), [])
        self.assertFalse(self.call("sessions", me="${AGENT_KIT_SESSION}", host="h1")[0])
        self.assertFalse(self.call("task_drop", me="${AGENT_KIT_SESSION}", host="h1", project="web", id=1)[0])


class TheLog(Server):
    def test_a_change_with_its_length_and_never_its_words(self):
        self.call("say", host="h1", session="cd34", text="twelve bytes")
        line = self.log()[-1]
        self.assertEqual({k: v for k, v in line.items() if k != "at"},
                         {"key": "boss", "tool": "say", "host": "h1", "session": "cd34", "bytes": 12, "exit": 0,
                          "result": "done"})
        self.assertRegex(line["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.call("task_add", host="h1", project="web", goal="é secret goal")
        self.assertEqual(self.log()[-1]["bytes"], len("é secret goal".encode()))
        with open(os.path.join(self.dir, mcp.LOG), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("twelve", text)
        self.assertNotIn("secret", text)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, mcp.LOG)).st_mode), 0o600)

    def test_a_refused_stop(self):
        self.call("stop", self.reader, host="h1", session="cd34")
        line = self.log()[-1]
        self.assertEqual((line["key"], line["tool"], line["session"], line["result"]), ("watcher", "stop", "cd34", "refused"))

    def test_reading_is_not_logged(self):
        for name in ("hosts", "sessions", "read", "tasks", "task"):
            self.call(name, self.reader, host="h1", session="ab12", project="web", id=1)
        self.assertEqual(self.log(), [])

    def test_the_log_is_moved_above_its_bound(self):
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, mcp.LOG), "w") as f:
            f.write("x" * (mcp.LOG_MAX + 1))
        self.call("stop", host="h1", session="cd34")
        self.assertEqual(len(self.log()), 1)
        self.assertEqual(os.path.getsize(os.path.join(self.dir, mcp.LOG + ".1")), mcp.LOG_MAX + 1)

    def test_the_refusals_before_a_key_are_counted(self):
        for _ in range(1000):
            self.server.refused_before_key("192.0.2.5", "401 no key")
        self.server.refused_before_key("192.0.2.5", "401 not a key of the server")
        self.server.refused_before_key("192.0.2.6", "403 another user")
        self.assertEqual(self.log(), [])          # nothing before the minute ends
        self.server.flush()
        lines = self.log()
        self.assertEqual([(r["from"], r["count"], r["reasons"], r["result"]) for r in lines],
                         [("192.0.2.5", 1001, {"401 no key": 1000, "401 not a key of the server": 1}, "refused"),
                          ("192.0.2.6", 1, {"403 another user": 1}, "refused")])
        self.assertNotIn("key", lines[0])

    def test_so_many_addresses_and_the_others(self):
        for n in range(300):
            self.server.refused_before_key("192.0.2.%d/%d" % (n % 250, n), "401 no key")
        self.server.flush()
        lines = self.log()
        self.assertEqual(len(lines), mcp.COUNTED_MOST + 1)
        self.assertEqual([r["count"] for r in lines if r["from"] == "others"], [300 - mcp.COUNTED_MOST])
        self.server.refused_before_key("192.0.2.1", "401 no key")   # a new minute counts anew
        self.server.flush()
        self.assertEqual(self.log()[-1]["from"], "192.0.2.1")


class Tailnet:
    """tailscale's word on an address: the owner's own at 100.64.0.1, another user's elsewhere"""

    def same_addr(self, addr):
        return addr == "100.64.0.1"

    def same_login(self, login):
        return login == "owner"


class TheDoor(Server):
    """http_api.mcp_admit: the page's network rules, then always a key of the MCP server"""

    def setUp(self):
        Server.setUp(self)
        import http_api
        self.admit = http_api.mcp_admit
        self.own = "the-centre-s-own-key"
        self.key = self.keys.add_mcp_key("bot", "read")
        test = self

        class Api:
            mcp, tailnet = test.server, Tailnet()

            def access_settings(self):
                return {"port": 8766, "centres": [], "key": test.own}
        self.api = Api()

    def door(self, client, key=None, **headers):
        headers = dict({"Host": "127.0.0.1:8766" if client == "127.0.0.1" else client + ":8766"}, **headers)
        if key:
            headers["Authorization"] = "Bearer " + key
        got = self.admit(self.api, client, headers)
        return got[1] if got[0] is None else got[0]["name"]

    def test_who_is_let_in(self):
        self.assertEqual(self.door("127.0.0.1", self.key), "bot")
        self.assertEqual(self.door("100.64.0.1", self.key), "bot")
        self.assertEqual(self.door("192.168.1.5", self.key), "bot")   # from a private network the MCP key is the key

    def test_who_is_refused(self):
        self.assertEqual(self.door("127.0.0.1"), 401)                  # loopback, where the page needs none
        self.assertEqual(self.door("100.64.0.1"), 401)                 # the owner's own Tailscale
        self.assertEqual(self.door("127.0.0.1", self.own), 401)        # the centre's own key
        self.assertEqual(self.door("192.168.1.5", self.own), 401)
        self.assertEqual(self.door("192.168.1.5"), 401)
        self.assertEqual(self.door("127.0.0.1", self.key + "x"), 401)
        self.assertEqual(self.door("100.64.0.2", self.key), 403)      # another Tailscale user
        self.assertEqual(self.door("203.0.113.4", self.key), 403)     # not a network the page is taken from
        self.assertEqual(self.door("127.0.0.1", self.key, Origin="http://evil.example"), 403)
        self.assertEqual(self.door("127.0.0.1", self.key, Host="evil.example:8766"), 403)
        self.server.flush()
        reasons = {}
        for line in self.log():
            for reason, n in line["reasons"].items():
                reasons[reason] = reasons.get(reason, 0) + n
        self.assertEqual(sum(reasons.values()), 10)
        self.assertEqual((reasons["401 no key"], reasons["401 not a key of the server"]), (2, 2))
        self.assertEqual((reasons["401 key needed"], reasons["401 wrong key"]), (1, 1))   # the page's words
        self.assertNotIn("key", self.log()[0])
        self.assertNotIn(self.own, json.dumps(self.log()))

    def test_a_key_taken_back_at_the_next_call(self):
        self.assertEqual(self.door("127.0.0.1", self.key), "bot")
        self.keys.remove_mcp_key("bot")
        self.assertEqual(self.door("127.0.0.1", self.key), 401)


class TheKeys(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.home = self._t.name
        self.dir = os.path.join(self.home, ".config", "agent-kit", "centre")
        self.keys = store.Store(self.dir)

    def tearDown(self):
        self._t.cleanup()

    def file(self):
        with open(os.path.join(self.dir, "mcp-keys.json"), encoding="utf-8") as f:
            return f.read()

    def test_a_key_is_kept_as_its_hash(self):
        key = self.keys.add_mcp_key("ci", "manage", ["web", "api", "web"])
        self.assertTrue(key.startswith(store.MCP_KEY_PREFIX))
        self.assertGreater(len(key), 40)
        self.assertNotIn(key, self.file())
        self.assertNotIn(key[len(store.MCP_KEY_PREFIX):], self.file())
        self.assertIn(store.mcp_hash(key), self.file())
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, "mcp-keys.json")).st_mode), 0o600)
        self.assertEqual(self.keys.mcp_key(key), {"name": "ci", "level": "manage", "projects": ["api", "web"]})
        self.assertIsNone(self.keys.mcp_key(key + "x"))
        self.assertIsNone(self.keys.mcp_key(key[:-1]))
        self.assertIsNone(self.keys.mcp_key(""))
        self.assertIsNone(self.keys.mcp_key(None))
        self.assertIsNone(self.keys.mcp_key(store.mcp_hash(key)))   # the hash is no key

    def test_the_centre_s_own_key_is_no_key_of_the_server(self):
        from access import load_key
        own = load_key(os.path.join(self.dir, "key"))
        self.keys.add_mcp_key("ci", "read")
        self.assertIsNone(self.keys.mcp_key(own))

    def test_what_is_refused(self):
        for name, level, projects in (("a b", "read", []), ("-x", "read", []), ("ci", "write", []), ("ci", "admin", []),
                                      ("ci", "read", ["a/b"]), ("ci", "read", [".."]), ("ci", "read", [""])):
            with self.assertRaises(store.Invalid, msg=(name, level, projects)):
                self.keys.add_mcp_key(name, level, projects)
        self.keys.add_mcp_key("ci", "read")
        with self.assertRaises(store.Invalid):
            self.keys.add_mcp_key("ci", "manage")

    def test_a_key_taken_back(self):
        key = self.keys.add_mcp_key("ci", "read")
        other = self.keys.add_mcp_key("bot", "manage")
        self.keys.remove_mcp_key("ci")
        self.assertIsNone(self.keys.mcp_key(key))
        self.assertEqual(self.keys.mcp_key(other)["name"], "bot")
        with self.assertRaises(store.Missing):
            self.keys.remove_mcp_key("ci")

    def test_a_record_not_in_the_store_s_form(self):
        key = self.keys.add_mcp_key("ci", "read")
        doc = json.loads(self.file())
        doc[0]["level"] = "root"
        with open(os.path.join(self.dir, "mcp-keys.json"), "w") as f:
            json.dump(doc, f)
        self.assertIsNone(self.keys.mcp_key(key))

    def test_the_command(self):
        def run(*argv):
            out, err = textio.StringIO(), textio.StringIO()
            return centre.mcp_key(list(argv), self.home, out, err), out.getvalue(), err.getvalue()
        rc, out, err = run("add", "ci", "manage", "web")
        self.assertEqual(rc, 0)
        key = out.strip()
        self.assertEqual(self.keys.mcp_key(key)["projects"], ["web"])
        self.assertIn("shown this once", err)
        self.assertNotIn(key, err)
        rc, out, err = run("list")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"^ci\tmanage\tweb\t\d{4}-\d\d-\d\d\n$")
        self.assertNotIn(key, out)
        self.assertEqual(run("add", "ci", "manage")[0], 2)
        self.assertEqual(run("add", "x", "write")[0], 2)
        self.assertEqual(run("remove", "nobody")[0], 2)
        self.assertEqual(run("bogus")[0], 2)
        self.assertEqual(run()[0], 2)
        self.assertEqual(run("remove", "ci")[0], 0)
        self.assertIsNone(self.keys.mcp_key(key))
        self.assertEqual(run("list")[1], "")

    def test_the_system_agent_s_key(self):
        """made at the owner's level for all projects, into the file its session's headersHelper prints, and never
        printed; made again, the one before is taken back in the same write"""
        def run(*argv):
            out, err = textio.StringIO(), textio.StringIO()
            return centre.mcp_key(list(argv), self.home, out, err), out.getvalue(), err.getvalue()
        path = os.path.join(self.dir, centre.SYSTEM_HEADERS)

        def key():
            with open(path, encoding="utf-8") as f:
                got = json.load(f)
            self.assertEqual(list(got), ["Authorization"])
            self.assertTrue(got["Authorization"].startswith("Bearer "))
            return got["Authorization"][len("Bearer "):]
        other = self.keys.add_mcp_key("ci", "read")
        rc, out, err = run("system")
        first = key()
        self.assertEqual((rc, out), (0, ""))
        self.assertNotIn(first, err)
        self.assertIn(path, err)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(self.keys.mcp_key(first), {"name": "system", "level": "manage", "projects": []})
        self.assertEqual(run("system")[0], 0)
        second = key()
        self.assertNotEqual(first, second)
        self.assertIsNone(self.keys.mcp_key(first))
        self.assertEqual(self.keys.mcp_key(second)["name"], "system")
        self.assertEqual([k["name"] for k in self.keys.mcp_keys()], ["ci", "system"])
        self.assertEqual(sorted(os.listdir(self.dir)), ["mcp-keys.json", centre.SYSTEM_HEADERS])
        self.assertNotIn(second, run("list")[1])
        self.assertEqual(run("remove", "system")[0], 0)
        self.assertFalse(os.path.lexists(path))
        self.assertIsNone(self.keys.mcp_key(second))
        self.assertEqual(self.keys.mcp_key(other)["name"], "ci")
        self.assertEqual(run("system", "x")[0], 2)

    def test_the_system_agent_s_key_file_is_made_new(self):
        """a link or a wider file left at the name of the new file is not written through: it is removed, and the
        new file is made of mode 600 in a folder of mode 700; with no key in the store, a remove takes the file"""
        def run(*argv):
            out, err = textio.StringIO(), textio.StringIO()
            return centre.mcp_key(list(argv), self.home, out, err), out.getvalue(), err.getvalue()
        path = os.path.join(self.dir, centre.SYSTEM_HEADERS)
        tmp = "%s.tmp%d" % (path, os.getpid())
        os.makedirs(self.dir, mode=0o755)
        os.chmod(self.dir, 0o755)
        target = os.path.join(self.home, "elsewhere")
        with open(target, "w") as f:
            f.write("theirs\n")
        os.symlink(target, tmp)
        self.assertEqual(run("system")[0], 0)
        with open(target) as f:
            self.assertEqual(f.read(), "theirs\n")
        self.assertFalse(os.path.lexists(tmp))
        self.assertFalse(os.path.islink(path))
        self.assertEqual(stat.S_IMODE(os.stat(self.dir).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT, 0o644)
        os.close(fd)
        os.chmod(tmp, 0o644)
        self.assertEqual(run("system")[0], 0)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertFalse(os.path.lexists(tmp))
        # the key gone from the store by another way: the file goes with the remove, which says there was no key
        self.keys.remove_mcp_key("system")
        self.assertEqual(run("remove", "system")[0], 2)
        self.assertFalse(os.path.lexists(path))

    def test_the_system_agent_s_key_in_a_new_home(self):
        def run(*argv):
            out, err = textio.StringIO(), textio.StringIO()
            return centre.mcp_key(list(argv), self.home, out, err), out.getvalue(), err.getvalue()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".config")))
        self.assertEqual(run("system")[0], 0)
        self.assertEqual(stat.S_IMODE(os.stat(self.dir).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, centre.SYSTEM_HEADERS)).st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
