"""test_mcp.py - kit/sessions/mcp.py: kit mcp list, add, take and remove, as kit-command says and the OpenSpec change
mcp-in-config, on a home folder of the test with claude and tmux faked: nothing of the user's is read or changed.
    python3 -m unittest discover -s tests"""
import io as textio, json, os, shutil, subprocess, tempfile, unittest

from kit import cli, config, plan
from kit.io import Io

TOKEN = "Bearer tok_secret_123"
VERSION = config.defaults()["version"]
DOCS = {"type": "http", "url": "https://docs.example/mcp", "headers": {"Authorization": TOKEN}}
BOARD = {"command": "board-server", "env": {"BOARD_KEY": "tok_board_456"}}
JUICE = {"type": "sse", "url": "https://juice.example/sse"}
SECRETS = ("tok_secret", "Bearer", "tok_board", "docs.example", "juice.example", "board-server")


class Tty(textio.StringIO):
    def isatty(self):
        return True


class FakeIo(Io):
    def __init__(self, home):
        Io.__init__(self, {"HOME": home, "PATH": "/usr/bin:/bin"}, home)
        self.out, self.err, self.inp = textio.StringIO(), textio.StringIO(), textio.StringIO()
        self.calls, self.rc, self.said = [], 0, ("Removed\n", "")
        self.listed, self.tmux_rc, self.tmux_err = "", 0, ""

    def claude(self, args, cwd):
        self.calls.append((list(args), cwd))
        return (self.rc,) + self.said

    def tmux(self, args, cwd=None):
        self.calls.append((["tmux"] + list(args), cwd))
        if self.tmux_rc:
            return self.tmux_rc, "", self.tmux_err
        return (0, self.listed, "") if self.listed else (1, "", "no server running on /tmp/tmux-1000/default")


class Home(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.web, self.api = os.path.join(self.home, "web"), os.path.join(self.home, "api")
        os.makedirs(self.web)
        os.makedirs(self.api)
        self.io = FakeIo(self.home)
        self.config = self.io.config

    def put(self, path, doc):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(doc if isinstance(doc, str) else json.dumps(doc))
        return path

    def state(self, doc):
        return self.put(self.io.claude_state, doc)

    def user(self, doc):
        return self.put(self.config, dict({"version": VERSION}, **doc))

    def bytes(self, path=None):
        with open(path or self.config, "rb") as f:
            return f.read()

    def read(self):
        return config.read_json(self.config)

    def run_kit(self, *args, stdin=None):
        self.io.out, self.io.err = textio.StringIO(), textio.StringIO()
        if stdin is not None:
            self.io.inp = stdin if isinstance(stdin, textio.StringIO) else textio.StringIO(stdin)
        return cli.main(["mcp"] + list(args), self.io)

    def said(self):
        return self.io.out.getvalue() + self.io.err.getvalue()

    def log(self):
        try:
            with open(self.io.log_path, encoding="utf-8") as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def no_secret(self):
        for text in (self.said(), json.dumps(self.log())):
            for secret in SECRETS:
                self.assertNotIn(secret, text)

    def claude_calls(self):
        return [c for c in self.io.calls if c[0][0] != "tmux"]

    def second_part(self):
        """the lines of kit mcp list after its empty line: Claude Code's files"""
        lines = self.io.out.getvalue().splitlines()
        return lines[lines.index("") + 1:]

    def first_part(self):
        lines = self.io.out.getvalue().splitlines()
        return lines[:lines.index("")]


class TheMcpCommand(Home):
    """the servers of Claude Code's files, as before mcp-in-config: the second part of kit mcp list"""

    def setUp(self):
        Home.setUp(self)
        self.state({
            "mcpServers": {"docs": DOCS},
            "projects": {self.web: {"mcpServers": {"db": {"command": "db-server", "env": {"DB_PASSWORD": "pw_1"}}}},
                         "/gone": {"allowedTools": []}}})
        self.put(os.path.join(self.api, ".mcp.json"), {"mcpServers": {"search": {"command": "search-server"}}})
        self.put(self.config, {"version": 2, "projects": {"api": {"folder": "~/api"}}})

    def test_the_list_holds_names_and_no_value(self):
        before = os.stat(self.io.claude_state).st_mtime_ns
        self.assertEqual(self.run_kit("list"), 0)
        self.assertEqual(self.first_part(), ["no MCP server in the kit's config"])
        part = self.second_part()
        rows = [line.split() for line in part[1:-1]]
        self.assertEqual(part[0].split(), ["NAME", "SCOPE", "FOLDER"])
        self.assertEqual(rows, [["docs", "user"], ["db", "local", self.web], ["search", "project", self.api]])
        self.assertEqual(part[-1], "remove one: kit mcp remove NAME SCOPE [FOLDER]")
        for secret in ("tok_secret", "Bearer", "pw_1", "https://docs.example", "db-server", "search-server"):
            self.assertNotIn(secret, self.io.out.getvalue())
        self.assertEqual(self.io.calls, [])
        self.assertEqual(os.stat(self.io.claude_state).st_mtime_ns, before)

    def test_no_file_no_server(self):
        os.remove(self.io.claude_state)
        os.remove(os.path.join(self.api, ".mcp.json"))
        self.assertEqual(self.run_kit("list"), 0)
        self.assertEqual(self.second_part(), ["no MCP server in Claude Code's files"])

    def test_a_name_that_is_not_printable(self):
        self.state({"mcpServers": {"bad\x1b[2Jname": {"command": "x"}}})
        self.assertEqual(self.run_kit("list"), 0)
        self.assertIn("bad?[2Jname", self.io.out.getvalue())
        self.assertNotIn("\x1b", self.io.out.getvalue())

    def test_a_server_removed_by_claude_code_s_command(self):
        before = self.bytes()
        self.assertEqual(self.run_kit("remove", "search", "project", self.api), 0)
        self.assertEqual(self.io.calls, [(["mcp", "remove", "search", "-s", "project"], self.api)])
        self.assertEqual(self.run_kit("remove", "docs", "user"), 0)
        self.assertEqual(self.io.calls[-1], (["mcp", "remove", "docs", "-s", "user"], self.home))
        self.assertEqual(self.run_kit("remove", "db", "local", "~/web"), 0)
        self.assertEqual(self.io.calls[-1], (["mcp", "remove", "db", "-s", "local"], self.web))
        log = self.log()
        self.assertEqual([(r["command"], r["server"], r["scope"], r["exit"]) for r in log],
                         [("mcp remove", "search", "project", 0), ("mcp remove", "docs", "user", 0),
                          ("mcp remove", "db", "local", 0)])
        self.assertEqual(log[0]["argv"], ["claude", "mcp", "remove", "search", "-s", "project"])
        self.assertNotIn("tok_secret", json.dumps(log))
        self.assertEqual(self.bytes(), before)

    def test_no_such_server(self):
        for args in (("none", "user"), ("db", "user"), ("db", "local", self.api), ("search", "local", self.api)):
            self.assertEqual(self.run_kit("remove", *args), 2, args)
            self.assertIn("no server %s" % args[0], self.io.err.getvalue())
        self.assertEqual((self.io.calls, self.log()), ([], []))

    def test_the_wrong_words(self):
        for args in ((), ("lists",), ("list", "api", "x"), ("list", "api", "--agnt", "dev"), ("remove", "docs"),
                     ("remove", "docs", "global"), ("remove", "docs", "user", self.web), ("remove", "db", "local"),
                     ("remove", "docs", "user", "--project", "api"), ("remove", "db", "local", "--project"),
                     ("add", "docs"), ("add", "docs", "--session", "--force"), ("take", "docs"),
                     ("take", "docs", "--session"), ("remove", "docs", "--agent"),
                     ("remove", "docs", "--project", "--session"), ("add", "docs", "--session", "--file", "--replace")):
            before = self.bytes()
            self.assertEqual(self.run_kit(*args), 2, args)
            self.assertIn("usage: kit mcp", self.io.err.getvalue(), args)
            self.assertEqual(self.bytes(), before)
        self.assertEqual(self.io.calls, [])

    def test_claude_code_s_command_fails(self):
        self.io.rc = 1
        self.assertEqual(self.run_kit("remove", "docs", "user"), 1)
        self.assertEqual((self.log()[0]["exit"], self.log()[0]["changes"]), (1, []))


class TheAdd(Home):
    def setUp(self):
        Home.setUp(self)
        self.user({"projects": {"web": {"folder": self.web}, "api": {"folder": self.api}}})
        self.docs = self.put(os.path.join(self.home, "docs.json"), DOCS)

    def test_a_server_for_one_project(self):
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", self.docs), 0, self.said())
        self.assertEqual(self.read()["projects"]["web"]["mcp_servers"], {"docs": DOCS})
        self.assertEqual(os.stat(self.config).st_mode & 0o777, 0o600)
        self.assertIn("docs written into project:web", self.io.out.getvalue())
        self.no_secret()

    def test_a_server_for_one_role(self):
        self.assertEqual(self.run_kit("add", "board", "--agent", "design", stdin=json.dumps(BOARD)), 0, self.said())
        user = self.read()
        self.assertEqual(user["agents"], {"design": {"mcp_servers": {"board": BOARD}}})
        f = config.fields(config.defaults(), user, "web", {"agent": "design"}, self.io.agent, self.io.agent_files)
        self.assertEqual(f["mcp_servers"], {"board": BOARD})
        self.assertTrue(f["role"].endswith("/content/agents/design.md"), f["role"])
        self.no_secret()

    def test_an_agent_whose_description_is_broken(self):
        self.put(os.path.join(self.io.own, "agents", "mine.json"), "{not json")
        self.assertEqual(self.run_kit("add", "board", "--agent", "mine", stdin=json.dumps(BOARD)), 0, self.said())
        self.assertEqual(self.read()["agents"]["mine"], {"mcp_servers": {"board": BOARD}})

    def test_a_name_the_layer_has(self):
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", self.docs), 0)
        before = self.bytes()
        other = self.put(os.path.join(self.home, "other.json"), {"command": "other"})
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", other), 2)
        self.assertIn("project:web has a server docs already; --replace", self.io.err.getvalue())
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", other, "--replace"), 0)
        self.assertEqual(self.read()["projects"]["web"]["mcp_servers"], {"docs": {"command": "other"}})

    def test_an_object_that_is_no_server(self):
        before = self.bytes()
        for text, said in (('{"command": "tok_secret_9",\n  "args": [tok_secret_9]}', "line 2, column 12: not JSON"),
                           ('{"command": "a",\n "env": {"K": "tok_secret_9", "K": "b"}}',
                            "line 2, column 9: an object with a key twice"),
                           ('["tok_secret_9"]', "no server"), ('"tok_secret_9"', "no server"), ("{}", "no server"),
                           ("", "line 1, column 1: not JSON"),
                           ('{"command": "tok_secret_9", "timeout": NaN}', "not JSON: NaN and Infinity are no numbers"),
                           ('{"command": "a", "env": {"K": -Infinity}}', "not JSON: NaN and Infinity are no numbers")):
            path = self.put(os.path.join(self.home, "bad.json"), text)
            self.assertEqual(self.run_kit("add", "docs", "--session", "--file", path), 2, text)
            self.assertIn("kit mcp add: %s: %s" % (path, said), self.io.err.getvalue())
            self.assertNotIn("tok_secret", self.said())
            self.assertNotIn('"K"', self.said())
            self.assertEqual(self.run_kit("add", "docs", "--session", stdin=text), 2, text)
            self.assertIn("the standard input: %s" % said, self.io.err.getvalue())
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.log(), [])

    def test_a_layer_there_is_not(self):
        before = self.bytes()
        for args in (("--project", "nope"), ("--agent", "nope"), (), ("--session", "--project", "web")):
            self.assertEqual(self.run_kit("add", "docs", *args, "--file", self.docs), 2, args)
            self.assertEqual(self.bytes(), before)
        self.assertEqual(self.run_kit("add", "docs", "--agent", "nope", "--file", self.docs), 2)
        self.assertIn("agent: nope: no such agent; there are cutter, design, dev", self.io.err.getvalue())
        self.assertEqual(self.run_kit("add", "docs", "--file", self.docs), 2)
        self.assertIn("one layer's key, and one only", self.io.err.getvalue())
        self.assertNotIn("agents", self.read())

    def test_a_name_the_config_does_not_take(self):
        for name in ("my docs", "-docs", ".docs", "docs/x"):
            self.assertEqual(self.run_kit("add", name, "--session", "--file", self.docs), 2, name)
            self.assertIn("letters, digits and . _ -", self.io.err.getvalue())
        self.assertNotIn("session", self.read())

    def test_nothing_to_read(self):
        self.assertEqual(self.run_kit("add", "docs", "--session", stdin=Tty()), 2)
        self.assertIn("--file FILE", self.io.err.getvalue())

    def test_no_config_yet(self):
        os.remove(self.config)
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 2)
        self.assertIn("kit start PROJECT", self.io.err.getvalue())
        self.assertFalse(os.path.lexists(self.config))

    def test_a_config_of_an_older_version(self):
        self.put(self.config, {"version": 2, "projects": {"web": {"folder": self.web}}})
        before = self.bytes()
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", self.docs), 0, self.said())
        self.assertEqual(self.bytes(self.config + ".v2"), before)
        new = self.read()
        self.assertEqual((new["version"], new["projects"]["web"]["mcp_servers"]), (VERSION, {"docs": DOCS}))
        self.assertIn(self.config + ".v2", self.io.out.getvalue())

    def test_a_refusal_on_a_config_of_an_older_version(self):
        self.put(self.config, {"version": 2, "projects": {"web": {"folder": self.web, "mcp_servers": {"docs": DOCS}}}})
        before = self.bytes()
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", self.docs), 2)
        self.assertEqual(self.bytes(), before)
        self.assertFalse(os.path.lexists(self.config + ".v2"))

    def test_a_config_of_a_later_version(self):
        self.put(self.config, {"version": VERSION + 1, "projects": {"web": {"folder": self.web}}})
        before = self.bytes()
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", self.docs), 2)
        self.assertIn("kit update", self.io.err.getvalue())
        self.assertEqual(self.bytes(), before)

    def test_a_config_that_is_wrong_elsewhere(self):
        self.user({"projects": {"web": {"folder": self.web}, "api": {"folder": self.api, "colour": "red"}}})
        before = self.bytes()
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", self.docs), 2)
        self.assertIn("projects.api.colour: a field the kit does not know", self.io.err.getvalue())
        self.assertEqual(self.bytes(), before)

    def test_a_server_that_reaches_another_engine(self):
        self.user({"projects": {"web": {"folder": self.web}, "oc": {"folder": self.api, "engine": "opencode"},
                                "cx": {"folder": self.api, "engine": "codex"}}})
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 0, self.said())
        out = self.io.out.getvalue()
        self.assertIn("a start of oc is refused while it has an MCP server", out)
        self.assertIn("--project NAME or --agent NAME", out)
        self.assertNotIn("cx", out)
        self.assertEqual(self.read()["session"]["mcp_servers"], {"docs": DOCS})

    def test_another_engine_by_an_agent_of_its_autostart(self):
        self.user({"projects": {"web": {"folder": self.web, "autostart": ["oc"]}},
                   "agents": {"oc": {"engine": "opencode"}}})
        self.assertEqual(self.run_kit("add", "docs", "--agent", "oc", "--file", self.docs), 0, self.said())
        self.assertIn("a start of web is refused", self.io.out.getvalue())

    def test_no_value_is_shown(self):
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 0)
        self.no_secret()
        record = self.log()[-1]
        self.assertEqual({k: v for k, v in record.items() if k != "time"},
                         {"command": "mcp add", "name": "docs", "layer": "session",
                          "mcp_servers": {"docs": plan.servers({"docs": DOCS})["docs"]}})
        self.assertEqual(record["mcp_servers"]["docs"]["type"], "http")
        self.assertTrue(record["mcp_servers"]["docs"]["url"].startswith("sha256:"))

    def test_a_type_that_is_no_type(self):
        path = self.put(os.path.join(self.home, "odd.json"), {"type": "tok_secret_typed", "command": "x"})
        self.assertEqual(self.run_kit("add", "odd", "--session", "--file", path), 0)
        self.assertTrue(self.log()[-1]["mcp_servers"]["odd"]["type"].startswith("sha256:"))
        self.assertNotIn("tok_secret", json.dumps(self.log()))
        for t in ("stdio", "http", "sse", "ws"):
            self.assertEqual(plan.shown({"mcp_servers": {"x": {"type": t}}})["mcp_servers"]["x"]["type"], t)


class TheRemove(Home):
    def setUp(self):
        Home.setUp(self)
        self.user({"session": {"mcp_servers": {"user": BOARD}},
                   "agents": {"design": {"mcp_servers": {"board": BOARD}}, "qa": {"model": "opus",
                                                                                  "mcp_servers": {"board": BOARD}}},
                   "projects": {"web": {"folder": self.web, "mcp_servers": {"docs": DOCS}},
                                "api": {"folder": self.api, "mcp_servers": {"docs": DOCS, "board": BOARD}}}})
        self.state({"mcpServers": {"docs": DOCS}})

    def test_a_server_removed_from_a_project(self):
        self.assertEqual(self.run_kit("remove", "docs", "--project", "api"), 0, self.said())
        self.assertEqual(self.read()["projects"]["api"]["mcp_servers"], {"board": BOARD})
        self.assertEqual(self.run_kit("remove", "docs", "--project", "web"), 0)
        self.assertEqual(self.read()["projects"]["web"], {"folder": self.web})
        self.assertEqual([{k: v for k, v in r.items() if k != "time"} for r in self.log()],
                         [{"command": "mcp remove", "name": "docs", "layer": "project:api"},
                          {"command": "mcp remove", "name": "docs", "layer": "project:web"}])

    def test_the_last_server_of_an_agent_s_group(self):
        self.assertEqual(self.run_kit("remove", "board", "--agent", "design"), 0)
        self.assertNotIn("design", self.read()["agents"])

    def test_an_agent_s_group_with_other_fields(self):
        self.assertEqual(self.run_kit("remove", "board", "--agent", "qa"), 0)
        self.assertEqual(self.read()["agents"]["qa"], {"model": "opus"})

    def test_a_server_the_layer_does_not_have(self):
        before = self.bytes()
        self.assertEqual(self.run_kit("remove", "board", "--project", "web"), 2)
        self.assertIn("project:web has no server board", self.io.err.getvalue())
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.log(), [])

    def test_a_server_of_a_description_file(self):
        mine = self.put(os.path.join(self.io.own, "agents", "mine.json"), {"mcp_servers": {"board": BOARD}})
        before = self.bytes()
        self.assertEqual(self.run_kit("remove", "board", "--agent", "mine"), 2)
        self.assertIn("the agent's description file %s has it, and the kit does not write that file" % mine,
                      self.io.err.getvalue())
        self.assertEqual(self.bytes(), before)
        self.no_secret()

    def test_claude_code_s_form(self):
        before = self.bytes()
        self.assertEqual(self.run_kit("remove", "docs", "user"), 0)
        self.assertEqual(self.claude_calls(), [(["mcp", "remove", "docs", "-s", "user"], self.home)])
        self.assertEqual(self.bytes(), before)

    def test_a_server_named_as_a_scope_is(self):
        self.assertEqual(self.run_kit("remove", "user", "--session"), 0, self.said())
        self.assertNotIn("mcp_servers", self.read()["session"])
        self.assertEqual(self.claude_calls(), [])

    def test_a_scope_and_a_layer_in_one_command(self):
        before = self.bytes()
        self.assertEqual(self.run_kit("remove", "docs", "user", "--project", "web"), 2)
        self.assertEqual((self.bytes(), self.claude_calls()), (before, []))


class TheTake(Home):
    def setUp(self):
        Home.setUp(self)
        self.user({"projects": {"web": {"folder": self.web}}})
        self.state({"mcpServers": {"juice": JUICE, "board": BOARD, "my docs": {"command": "x"}},
                    "projects": {self.web: {"mcpServers": {"db": {"command": "db"}}}}})

    def test_a_server_of_the_user_s_scope_for_one_role(self):
        self.assertEqual(self.run_kit("take", "juice", "user", "--agent", "design"), 0, self.said())
        self.assertEqual(self.read()["agents"]["design"], {"mcp_servers": {"juice": JUICE}})
        self.assertEqual(self.claude_calls(), [(["mcp", "remove", "juice", "-s", "user"], self.home)])
        self.assertIn("juice moved from Claude Code's user scope into agent:design", self.io.out.getvalue())
        record = {k: v for k, v in self.log()[-1].items() if k != "time"}
        self.assertEqual(record, {"command": "mcp take", "name": "juice", "layer": "agent:design",
                                  "mcp_servers": plan.servers({"juice": JUICE}), "written": True, "exit": 0})
        self.no_secret()

    def test_the_removal_fails_then_runs_again(self):
        self.io.rc, self.io.said = 1, ("", "No MCP server found\n")
        self.assertEqual(self.run_kit("take", "board", "user", "--session"), 1)
        self.assertIn("No MCP server found", self.io.err.getvalue())
        self.assertIn("board is in session of the config and still in Claude Code's user scope", self.io.err.getvalue())
        self.assertEqual(self.read()["session"]["mcp_servers"], {"board": BOARD})
        before = self.bytes()
        self.io.rc, self.io.said, self.io.listed = 0, ("Removed\n", ""), "ab12 web\n"
        self.io.calls = []
        self.assertEqual(self.run_kit("take", "board", "user", "--session"), 0)
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.io.calls, [(["mcp", "remove", "board", "-s", "user"], self.home)])
        self.assertNotIn("ab12", self.io.out.getvalue())
        self.assertNotIn("Removed", self.io.out.getvalue())
        self.assertEqual([(r["written"], r["exit"]) for r in self.log()], [(True, 1), (False, 0)])
        self.no_secret()

    def test_a_name_the_layer_has_with_another_value(self):
        self.user({"projects": {"web": {"folder": self.web, "mcp_servers": {"juice": {"command": "other"}}}}})
        before = self.bytes()
        self.assertEqual(self.run_kit("take", "juice", "user", "--project", "web"), 2)
        self.assertIn("kit mcp remove juice --project web", self.io.err.getvalue())
        self.assertEqual((self.bytes(), self.claude_calls(), self.log()), (before, [], []))

    def test_no_such_server(self):
        before = self.bytes()
        self.assertEqual(self.run_kit("take", "none", "user", "--session"), 2)
        self.assertIn("no server none in Claude Code's user scope", self.io.err.getvalue())
        self.assertEqual((self.bytes(), self.claude_calls()), (before, []))
        os.remove(self.io.claude_state)
        self.assertEqual(self.run_kit("take", "juice", "user", "--session"), 2)

    def test_a_name_the_config_does_not_take(self):
        before = self.bytes()
        self.assertEqual(self.run_kit("take", "my docs", "user", "--session"), 2)
        self.assertIn("letters, digits and . _ -", self.io.err.getvalue())
        self.assertEqual((self.bytes(), self.claude_calls()), (before, []))

    def test_another_scope(self):
        before = self.bytes()
        for args in (("juice", "project", "--project", "web"), ("db", "local", "--project", "web")):
            self.assertEqual(self.run_kit("take", *args), 2, args)
            self.assertIn("only a server of the user's scope is taken", self.io.err.getvalue())
        self.assertEqual((self.bytes(), self.claude_calls()), (before, []))

    def test_a_server_with_a_value_json_does_not_have(self):
        before = self.bytes()
        self.state('{"mcpServers": {"nan": {"command": "tok_secret_9", "timeout": NaN}}}')
        self.assertEqual(self.run_kit("take", "nan", "user", "--session"), 2)
        self.assertIn("the server nan of Claude Code's user scope is no object the config takes", self.io.err.getvalue())
        self.assertEqual((self.bytes(), self.claude_calls(), self.log()), (before, [], []))
        self.assertNotIn("tok_secret", self.said())

    def test_a_server_with_a_sign_in(self):
        for i, t in enumerate(("http", "sse", "ws", "stdio")):
            name = "remote%d" % i
            self.state({"mcpServers": {name: {"type": t, "url": "https://juice.example/%s" % t}}})
            self.assertEqual(self.run_kit("take", name, "user", "--session"), 0, self.said())
            note = "its sign-in may be asked again in the session"
            self.assertEqual(note in self.io.out.getvalue(), t != "stdio", t)
            self.assertNotIn("juice.example", self.said())


class TheLists(Home):
    def setUp(self):
        Home.setUp(self)
        self.user({"session": {"mcp_servers": {"docs": DOCS}},
                   "projects": {"web": {"folder": self.web, "agent": "dev", "mcp_servers": {"board": BOARD}}}})
        self.state({"mcpServers": {"juice": JUICE}})

    def rows(self):
        return [line.split() for line in self.io.out.getvalue().splitlines()]

    def test_the_whole_list(self):
        self.assertEqual(self.run_kit("list"), 0)
        self.assertEqual(self.first_part(), ["%-24s %s" % ("NAME", "LAYER"), "%-24s %s" % ("docs", "session"),
                                             "%-24s %s" % ("board", "project:web"),
                                             "remove one: kit mcp remove NAME --session|--agent NAME|--project NAME"])
        part = self.second_part()
        self.assertEqual([line.split() for line in part[1:-1]], [["juice", "user"]])
        self.assertEqual(part[-1], "remove one: kit mcp remove NAME SCOPE [FOLDER]")
        self.no_secret()

    def test_no_server_in_the_config(self):
        self.user({"projects": {"web": {"folder": self.web}}})
        self.assertEqual(self.run_kit("list"), 0)
        self.assertEqual(self.first_part(), ["no MCP server in the kit's config"])

    def test_a_config_that_cannot_be_read(self):
        self.put(self.config, "{")
        self.assertEqual(self.run_kit("list"), 2)
        self.assertEqual(self.run_kit("list", "web"), 2)

    def test_one_project_s_servers(self):
        self.assertEqual(self.run_kit("list", "web"), 0, self.said())
        self.assertEqual(self.rows(), [["NAME", "FROM", "FOLDER"], ["docs", "config"], ["board", "config"],
                                       ["juice", "user"], ["strict:", "no"]])
        self.no_secret()

    def test_another_agent(self):
        self.user({"agents": {"design": {"mcp_servers": {"juice": JUICE}}},
                   "projects": {"web": {"folder": self.web, "agent": "dev"}}})
        self.state({})
        self.assertEqual(self.run_kit("list", "web", "--agent", "design"), 0, self.said())
        self.assertIn(["juice", "config"], self.rows())
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertNotIn("juice", self.io.out.getvalue())

    def test_a_strict_session(self):
        self.user({"projects": {"web": {"folder": self.web, "mcp_strict": True, "mcp_servers": {"board": BOARD}}}})
        self.put(os.path.join(self.web, ".mcp.json"), {"mcpServers": {"repo": {"command": "r"}}})
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertEqual(self.rows(), [["NAME", "FROM", "FOLDER"], ["board", "config"], ["strict:", "yes"]])

    def test_a_repository_s_file_and_one_of_a_folder_above(self):
        self.user({"projects": {"web": {"folder": self.web}}})
        self.state({})
        self.put(os.path.join(self.web, ".mcp.json"), {"mcpServers": {"repo": {"command": "r"}}})
        self.put(os.path.join(self.home, ".mcp.json"), {"mcpServers": {"up": {"command": "u"}}})
        self.assertEqual(self.run_kit("list", "web"), 0)
        rows = self.rows()
        self.assertIn(["repo", "project", self.web], rows)
        self.assertIn(["up", "project", self.home], rows)
        self.assertLess(rows.index(["repo", "project", self.web]), rows.index(["up", "project", self.home]))
        self.user({"projects": {"web": {"folder": self.web, "project_config": False}}})
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertNotIn("repo", self.io.out.getvalue())
        self.assertNotIn("up ", self.io.out.getvalue())

    def git(self, *args):
        subprocess.run(["git"] + list(args), check=True, capture_output=True,
                       env={"HOME": self.home, "PATH": self.io.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"})

    @unittest.skipUnless(shutil.which("git"), "no git")
    def test_a_local_server(self):
        self.io.environ["PATH"] = os.environ["PATH"]        # git may be in the user's own folder of commands
        repo, tree = os.path.join(self.home, "repo"), os.path.join(self.home, "tree")
        self.git("init", "-q", repo)
        self.git("-C", repo, "-c", "user.name=t", "-c", "user.email=t", "commit", "-q", "--allow-empty", "-m", "x")
        self.git("-C", repo, "worktree", "add", "-q", tree)
        os.makedirs(os.path.join(repo, "sub"))
        self.state({"projects": {repo: {"mcpServers": {"db": {"command": "db"}}},
                                 tree: {"mcpServers": {"wt": {"command": "wt"}}}}})
        for folder in (tree, os.path.join(repo, "sub"), repo):
            self.user({"projects": {"web": {"folder": folder}}})
            self.assertEqual(self.run_kit("list", "web"), 0, self.said())
            self.assertEqual(self.rows()[1:-1], [["db", "local", repo]], folder)
            self.user({"projects": {"web": {"folder": folder, "project_config": False}}})
            self.assertEqual(self.run_kit("list", "web"), 0)
            self.assertNotIn("db", self.io.out.getvalue())

    @unittest.skipUnless(shutil.which("git"), "no git")
    def test_the_key_of_a_submodule_a_bare_repository_and_a_git_folder_elsewhere(self):
        """the keys measured with claude mcp add -s local (design.md): a submodule's and a separate git folder's own
        top; for a linked worktree of a bare repository or of a git folder elsewhere, that common folder itself"""
        self.io.environ["PATH"] = os.environ["PATH"]
        w = lambda *p: os.path.join(self.home, *p)
        ident = ("-c", "user.name=t", "-c", "user.email=t")
        self.git("init", "-q", w("main"))
        self.git("-C", w("main"), *ident, "commit", "-q", "--allow-empty", "-m", "x")
        self.git("init", "-q", w("subsrc"))
        self.git("-C", w("subsrc"), *ident, "commit", "-q", "--allow-empty", "-m", "s")
        self.git("-C", w("main"), "-c", "protocol.file.allow=always", "submodule", "add", "-q", w("subsrc"), "sub")
        os.makedirs(w("main", "sub", "deep"))
        self.git("init", "-q", "--separate-git-dir=" + w("sepgit"), w("sep"))
        self.git("-C", w("sep"), *ident, "commit", "-q", "--allow-empty", "-m", "x")
        self.git("-C", w("sep"), "worktree", "add", "-q", w("sepwt"))
        self.git("clone", "-q", "--bare", w("main"), w("bare.git"))
        self.git("-C", w("bare.git"), "worktree", "add", "-q", w("barewt"))
        keys = {w("main", "sub", "deep"): w("main", "sub"), w("sep"): w("sep"), w("sepwt"): w("sepgit"),
                w("barewt"): w("bare.git")}
        self.state({"projects": dict({k: {"mcpServers": {"s%d" % i: {"command": "x"}}}
                                      for i, k in enumerate(sorted(set(keys.values())))},
                                     **{w("main", ".git", "modules"): {"mcpServers": {"wrong": {"command": "x"}}},
                                        self.home: {"mcpServers": {"wrong": {"command": "x"}}}})})
        names = {k: "s%d" % i for i, k in enumerate(sorted(set(keys.values())))}
        for folder, key in keys.items():
            self.user({"projects": {"web": {"folder": folder}}})
            self.assertEqual(self.run_kit("list", "web"), 0, self.said())
            self.assertEqual(self.rows()[1:-1], [[names[key], "local", key]], folder)

    def test_the_agents_cannot_be_read(self):
        def denied(*args):
            raise PermissionError(13, "Permission denied", os.path.join(self.home, "agents"))
        self.io.agent = self.io.agent_files = denied
        self.assertEqual(self.run_kit("list", "web"), 1)
        self.assertIn("kit mcp list: ", self.io.err.getvalue())
        self.assertIn("Permission denied", self.io.err.getvalue())

    def test_a_local_server_of_a_folder_above(self):
        plain = os.path.join(self.home, "plain")
        os.makedirs(os.path.join(plain, "web"))
        self.user({"projects": {"web": {"folder": os.path.join(plain, "web")}}})
        self.state({"projects": {plain: {"mcpServers": {"db": {"command": "db"}}}}})
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertEqual(self.io.out.getvalue(), "no MCP server\nstrict: no\n")

    def test_one_name_in_two_of_claude_code_s_files(self):
        self.user({"projects": {"web": {"folder": self.web}}})
        self.state({"mcpServers": {"docs": DOCS}})
        self.put(os.path.join(self.web, ".mcp.json"), {"mcpServers": {"docs": {"command": "d"}}})
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertEqual(self.rows()[1:3], [["docs", "user"], ["docs", "project", self.web]])

    def test_a_name_with_a_control_character(self):
        self.state({"mcpServers": {"ju\x1bice": JUICE, "x‮y": JUICE}})
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertIn(["ju?ice", "user"], self.rows())
        self.assertIn(["x?y", "user"], self.rows())

    def test_one_name_in_the_config_and_outside_it(self):
        self.state({"mcpServers": {"docs": DOCS}})
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertEqual([r for r in self.rows() if r[0] == "docs"], [["docs", "config"]])

    def test_no_server(self):
        self.user({"projects": {"web": {"folder": self.web}}})
        os.remove(self.io.claude_state)
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertEqual(self.io.out.getvalue(), "no MCP server\nstrict: no\n")

    def test_a_file_of_claude_code_s_that_cannot_be_read(self):
        self.user({"projects": {"web": {"folder": self.web}}})
        for bad in ("{", '{"mcpServers": {"a": 1, "a": 2}}', "[" * 100000):
            self.put(self.io.claude_state, bad)
            self.assertEqual(self.run_kit("list", "web"), 0, bad[:10])
            self.assertEqual(self.io.out.getvalue(), "no MCP server\nstrict: no\n")
        os.remove(self.io.claude_state)
        os.makedirs(self.io.claude_state)
        os.makedirs(os.path.join(self.web, ".mcp.json"))
        self.assertEqual(self.run_kit("list", "web"), 0)
        self.assertEqual(self.io.out.getvalue(), "no MCP server\nstrict: no\n")

    def test_a_project_there_is_not(self):
        self.assertEqual(self.run_kit("list", "nope"), 2)
        self.assertIn("no project nope", self.io.err.getvalue())

    def test_an_agent_there_is_not(self):
        self.assertEqual(self.run_kit("list", "web", "--agent", "nope"), 2)
        self.assertEqual(self.io.err.getvalue().splitlines()[0].split(";")[0], "agent: nope: no such agent")
        self.user({"projects": {"web": {"folder": self.web, "agent": "nope"}}})
        self.assertEqual(self.run_kit("list", "web"), 2)
        self.assertIn("agent: nope: no such agent", self.io.err.getvalue())


class TheSessions(Home):
    """the running sessions a change would change: tmux faked, their kept files written as a start keeps them"""

    def setUp(self):
        Home.setUp(self)
        self.user({"projects": {"web": {"folder": self.web, "agent": "dev"},
                                "api": {"folder": self.api, "mcp_servers": {"docs": DOCS}}}})
        self.docs = self.put(os.path.join(self.home, "docs.json"), DOCS)
        self.juice = self.put(os.path.join(self.home, "juice.json"), JUICE)

    def kept(self, sid, project, keys, servers, agent=None):
        self.put(self.io.session_file(sid), plan.kept({"id": sid, "project": project, "keys": keys, "mcp": None,
                                                       "config": {"agent": agent, "mcp_servers": servers}}))

    def running(self, *pairs):
        self.io.listed = "".join("%s %s\n" % p for p in pairs)

    def named(self):
        out = self.io.out.getvalue()
        return [line.split()[2] for line in out.splitlines() if line.startswith("  kit restart ")]

    def untold(self):
        lines = self.io.out.getvalue().splitlines()
        if not any("cannot be told" in line for line in lines):
            return []
        at = [i for i, line in enumerate(lines) if "cannot be told" in line][0]
        return [line.split()[0] for line in lines[at + 1:] if line.startswith("  ")]

    def test_a_project_s_running_session(self):
        self.kept("ab12", "web", [], {}, "dev")
        self.running(("ab12", "web"))
        self.assertEqual(self.run_kit("add", "docs", "--project", "web", "--file", self.docs), 0, self.said())
        self.assertEqual(self.named(), ["ab12"])
        self.assertIn("kit restart ab12", self.io.out.getvalue())
        self.assertEqual([c[0][1] for c in self.io.calls if c[0][0] == "tmux"], ["list-sessions"])

    def test_a_session_the_change_does_not_touch(self):
        self.kept("cd34", "api", [], {"docs": DOCS})
        self.running(("cd34", "api"))
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.juice), 0)
        self.assertEqual(self.named(), [])
        self.assertIn("no running session would differ; a session gets the change at its next start",
                      self.io.out.getvalue())

    def test_sessions_of_two_agents(self):
        self.kept("ab12", "web", ["--agent", "design"], {}, "design")
        self.kept("cd34", "web", [], {}, "dev")
        self.kept("ef56", "api", ["--new"], {"docs": DOCS})
        self.running(("ab12", "web"), ("cd34", "web"), ("ef56", "api"))
        self.assertEqual(self.run_kit("add", "juice", "--agent", "design", "--file", self.juice), 0, self.said())
        self.assertEqual(self.named(), ["ab12"])
        self.assertEqual(self.untold(), [])

    def test_a_project_whose_agent_changed(self):
        self.kept("ab12", "web", [], {}, "dev")
        self.running(("ab12", "web"))
        self.user({"projects": {"web": {"folder": self.web, "agent": "design"}}})
        self.assertEqual(self.run_kit("add", "juice", "--agent", "design", "--file", self.juice), 0, self.said())
        self.assertEqual(self.named(), ["ab12"])

    def test_a_removal(self):
        self.kept("ef56", "api", [], {"docs": DOCS})
        self.running(("ef56", "api"))
        self.assertEqual(self.run_kit("remove", "docs", "--project", "api"), 0, self.said())
        self.assertEqual(self.named(), ["ef56"])

    def test_sessions_that_cannot_be_told(self):
        self.kept("ab12", "gone", [], {})
        self.kept("ef56", "web", ["--agent", "nope"], {})
        self.put(self.io.session_file("gh78"), "{")
        self.running(("ab12", "gone"), ("cd34", "web"), ("ef56", "web"), ("gh78", "web"))
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 0, self.said())
        self.assertEqual(self.untold(), ["ab12", "cd34", "ef56", "gh78"])
        self.assertNotIn("no running session would differ", self.io.out.getvalue())

    def test_a_kept_file_of_another_session(self):
        self.put(self.io.session_file("ab12"), plan.kept({"id": "zz99", "project": "web", "keys": [], "mcp": None,
                                                          "config": {"agent": "dev", "mcp_servers": {}}}))
        self.put(self.io.session_file("cd34"), plan.kept({"id": "cd34", "project": "web", "keys": [], "mcp": None,
                                                          "config": {"agent": "dev", "mcp_servers": None}}))
        self.put(self.io.session_file("ef56"), {"id": "ef56", "project": "web", "keys": [],
                                                "config": {"mcp_servers": ["docs"]}})
        self.running(("ab12", "web"), ("cd34", "web"), ("ef56", "web"))
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 0, self.said())
        self.assertEqual((self.named(), self.untold()), ([], ["ab12", "cd34", "ef56"]))

    def test_the_agents_cannot_be_read_after_the_write(self):
        def denied(*args):
            raise PermissionError(13, "Permission denied", os.path.join(self.home, "agents"))
        self.kept("ab12", "web", [], {}, "dev")
        self.running(("ab12", "web"))
        self.io.agent = denied              # an agent's description, read after the write; its list is read before
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 0, self.said())
        self.assertEqual(self.read()["session"]["mcp_servers"], {"docs": DOCS})
        self.assertEqual((self.named(), self.untold()), ([], ["ab12"]))

    def test_the_sessions_cannot_be_read(self):
        self.io.tmux_rc, self.io.tmux_err = 1, "server exited unexpectedly"
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 0)
        self.assertIn("the running sessions could not be read", self.io.out.getvalue())
        self.assertEqual(self.read()["session"]["mcp_servers"], {"docs": DOCS})

    def test_no_session_is_running(self):
        self.assertEqual(self.run_kit("add", "docs", "--session", "--file", self.docs), 0)
        self.assertIn("no running session would differ", self.io.out.getvalue())
        self.no_secret()


if __name__ == "__main__":
    unittest.main()
