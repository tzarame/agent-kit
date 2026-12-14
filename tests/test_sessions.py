"""test_sessions.py - kit/sessions and kit/cli.py: kit start (each check before each write, the dry run, the first
config, the clone, the session's config, the log), kit run, list, attach and kill, as kit-command, agent-launch,
profiles and session-settings say. Each test has a home folder of its own and fake processes; one test runs the real
tmux on a server of its own, and one the real install/gh-app.sh env with a dummy key, when bash and tmux are there.
    python3 -m unittest discover -s tests"""
import io as textio, json, os, re, shutil, stat, tempfile, threading, time, unittest
from unittest import mock

from kit import cli, config, plan
from kit.sessions import autostart, past, run, start, tmux
from kit.io import LOG_MAX, ROOT, Io


def plan_flag(argv, name):
    """the value after the flag, or None"""
    return argv[argv.index(name) + 1] if name in argv else None


class Replaced(Exception):
    """the fake exec: the process would be replaced here"""


# Claude Code's screen when it waits for a message (2.1.337): its prompt in a box of two lines
IDLE = "\u2500" * 40 + "\n\u276f \n" + "\u2500" * 40 + "\n  ? for shortcuts\n"


class FakeIo(Io):
    """the kit's io with a home folder of the test, and tmux, gh, gh-app.sh, the terminal and exec recorded"""

    def __init__(self, home, environ=None):
        Io.__init__(self, dict({"HOME": home, "PATH": "/usr/bin:/bin"}, **(environ or {})), home)
        self.out, self.err, self.inp = textio.StringIO(), textio.StringIO(), textio.StringIO()
        self.signed, self.login_works = True, False
        self.calls, self.ids, self.machine, self.listed = [], ["ab12", "cd34", "ef56"], "", ""
        self.answers, self.running, self.clone_rc, self.terminal = {"capture-pane": (0, IDLE, "")}, set(), 0, False
        self.lacking, self.prepare_rc = [], 0
        self.issues_answer, self.visibility_answer = (0, "[]", ""), (0, '{"visibility": "PRIVATE"}', "")

    def unready(self):
        return list(self.lacking)

    def prepare(self):
        self.calls.append(("prepare",))
        if self.prepare_rc == 0:
            self.lacking = []
        return self.prepare_rc

    def machine_text(self):
        self.calls.append(("machine",))
        if isinstance(self.machine, Exception):
            raise self.machine
        return self.machine

    def github(self, env):
        self.calls.append(("github",))
        return self.signed

    def github_login(self, env):
        self.calls.append(("github_login",))
        self.signed = self.login_works
        return 0 if self.login_works else 1

    def issues(self, repo, env, most, label=""):
        self.calls.append(("issues", repo, env, most, label))
        return self.issues_answer

    def visibility(self, repo, env):
        self.calls.append(("visibility", repo, env))
        return self.visibility_answer

    def clone(self, repo, folder, env):
        self.calls.append(("clone", repo, folder, env))
        if self.clone_rc == 0:
            os.makedirs(folder)
        return self.clone_rc

    def tmux(self, args, cwd=None):
        self.calls.append(("tmux", list(args), cwd))
        if args[0] == "list-sessions":
            return (0, self.listed, "") if self.listed else (1, "", "no server running")
        if args[0] == "has-session":
            return (0, "", "") if args[2] in ["=" + r for r in self.running] else (1, "", "can't find session")
        return self.answers.get(args[0], (0, "", ""))

    def new_id(self):
        return self.ids.pop(0) if self.ids else "zz99"

    def spawn(self, args):
        self.calls.append(("spawn", list(args)))

    def tty(self):
        return self.terminal

    def wait(self):
        self.calls.append(("wait",))

    def pause(self, seconds):
        self.calls.append(("pause", seconds))

    def chdir(self, folder):
        self.calls.append(("chdir", folder))

    def exec(self, argv, env):
        self.calls.append(("exec", argv, env))
        raise Replaced()


def a_later_release():
    """the kit of a release 2 whose model's default went from haiku to sonnet, for the tests of the migration"""
    kit = dict(config.defaults(), version=2)
    return mock.patch.multiple(config, defaults=lambda path=None: json.loads(json.dumps(kit)),
                               MIGRATIONS=((2, (("default", "session.model", "haiku", "sonnet"),)),))


class Home(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self._t.name)
        self.io = FakeIo(self.home)

    def tearDown(self):
        self._t.cleanup()

    def folder(self, *parts):
        p = os.path.join(self.home, *parts)
        os.makedirs(p, exist_ok=True)
        return p

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def user(self, doc):
        return self.put(self.io.config, json.dumps(doc))

    def start(self, *args):
        return start.start(self.io, list(args))

    def calls(self, kind):
        return [c for c in self.io.calls if c[0] == kind]

    def log(self):
        with open(self.io.log_path, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def files(self):
        """each file under the home folder"""
        return sorted(os.path.relpath(os.path.join(d, f), self.home) for d, _, fs in os.walk(self.home) for f in fs)

    def session(self, sid="ab12"):
        return config.read_json(self.io.session_file(sid))


class TheStart(Home):
    def test_a_size_of_one_project_that_claude_code_does_not_take(self):
        """the project's start is refused, with nothing written and no session; another project of the same config
        starts"""
        web, api = self.folder("web"), self.folder("api")
        self.user({"version": 3, "projects": {"web": {"folder": web, "compact_window": 50000},
                                              "api": {"folder": api}}})
        self.assertEqual(self.start("web"), 2)
        self.assertEqual(self.io.err.getvalue(),
                         "compact_window: 50000 is under 100000, the least Claude Code takes for the size it compacts "
                         "at\n")
        self.assertEqual([c[1][0] for c in self.calls("tmux")], ["has-session"])   # the look for a free ID alone
        self.assertFalse(os.path.exists(os.path.dirname(self.io.session_file("ab12"))))
        self.assertFalse(os.path.exists(self.io.log_path))
        self.assertEqual(self.start("api"), 0)
        self.assertEqual(self.session("cd34")["project"], "api")

    def test_the_first_start(self):
        web = self.folder("web")
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.io.out.getvalue(), "started ab12; open it: kit attach ab12\n")
        saved = config.read_json(self.io.config)
        self.assertEqual(saved["projects"], {"web": {"folder": web}})
        self.assertEqual(dict(saved, projects={}), config.defaults())
        doc = self.session()
        self.assertEqual((doc["id"], doc["project"], doc["folder"]), ("ab12", "web", web))
        self.assertEqual(doc["argv"][:3], ["claude", "--permission-mode", "auto"])
        self.assertEqual(doc["env"][plan.SESSION_VAR], "ab12")
        self.assertEqual(self.calls("tmux"), [("tmux", ["has-session", "-t", "=ab12"], None),
                                              ("tmux", tmux.new_session("ab12", "web", self.io.python, self.io.main),
                                               web),
                                              ("tmux", ["capture-pane", "-p", "-t", "=ab12:"], None)])

    def test_the_session_s_files_are_the_user_s_only(self):
        self.folder("web")
        self.start("web")
        for p in (self.io.config, self.io.session_file("ab12"), self.io.log_path):
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600, p)

    def test_the_log_has_each_change(self):
        web = self.folder("web")
        self.start("web", "--opus")
        (record,) = self.log()
        self.assertEqual((record["command"], record["project"], record["id"]), ("start", "web", "ab12"))
        self.assertEqual(record["session"]["keys"], ["--opus"])
        self.assertEqual([next(iter(c)) for c in record["changes"]], ["copy", "add", "trust", "write", "tmux"])
        self.assertEqual(record["changes"][0]["content"], config.defaults())
        self.assertEqual(record["changes"][1]["entry"], {"folder": web})
        self.assertNotIn("error", record)

    def test_a_full_log(self):
        self.folder("web")
        self.put(self.io.log_path, "x" * (LOG_MAX + 1))
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(os.path.getsize(self.io.log_path + ".1"), LOG_MAX + 1)
        self.assertEqual([r["command"] for r in self.log()], ["start"])

    def test_a_token_is_only_its_fingerprint_in_the_log(self):
        self.folder("web")
        self.user({"projects": {"web": {"folder": self.home + "/web", "env": {"GH_TOKEN": "s3cret-value"}}}})
        self.assertEqual(self.start("web"), 0)
        with open(self.io.log_path, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("s3cret-value", text)
        self.assertIn(plan.fingerprint("s3cret-value"), text)
        self.assertEqual(self.session()["env"]["GH_TOKEN"], "s3cret-value")

    def test_the_address_of_a_repository_is_its_name(self):
        for word in ("https://github.com/acme/web", "https://github.com/acme/web/", "https://github.com/acme/web.git",
                     "git@github.com:acme/web.git"):
            self.assertEqual(plan.parse_start([word])[:2], plan.parse_start(["acme/web"])[:2], word)

    def test_a_new_conversation_by_its_key(self):
        web = self.folder("web")
        self.start("web")
        self.assertNotIn("--continue", self.session()["argv"])      # the folder has no conversation yet
        self.put(os.path.join(self.home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", web), "c.jsonl"), "{}")
        self.start("web")
        self.assertIn("--continue", self.session("cd34")["argv"])
        self.assertEqual(self.session("cd34")["keys"], [])
        self.start("web", "--new")
        self.assertNotIn("--continue", self.session("ef56")["argv"])
        self.assertEqual(self.session("ef56")["keys"], ["--new"])
        self.io.ids = ["gh78"]
        self.start("web")                                           # the key was for that start only
        self.assertIn("--continue", self.session("gh78")["argv"])

    def test_a_machine_not_ready_is_prepared_first(self):
        self.folder("web")
        self.io.lacking = ["tmux", "first-run"]
        self.assertEqual(self.start("web"), 0)
        self.assertIn(("prepare",), self.io.calls)
        self.assertIn("not ready (tmux, first-run): preparing it", self.io.err.getvalue())
        self.assertEqual(self.log()[0]["prepare"], ["tmux", "first-run"])
        self.assertEqual(len(self.calls("tmux")), 3)
        self.io.calls = []
        self.start("web")                                           # ready now: not prepared again
        self.assertNotIn(("prepare",), self.io.calls)

    def test_a_machine_that_cannot_be_prepared_starts_nothing(self):
        self.folder("web")
        self.io.lacking, self.io.prepare_rc = ["tmux"], 1
        self.assertEqual(self.start("web"), 1)
        self.assertIn("not ready (tmux); no session started", self.io.err.getvalue())
        self.assertEqual([c for c in self.calls("tmux") if c[1][0] == "new-session"], [])
        self.assertFalse(os.path.lexists(self.io.session_file("ab12")))

    def test_the_folder_is_marked_trusted_once_the_other_keys_kept(self):
        web = self.folder("web")
        self.put(self.io.claude_state, json.dumps({"oauthAccount": {"x": 1}, "projects": {"/other": {"a": 1}}}))
        self.assertEqual(self.start("web"), 0)
        with open(self.io.claude_state, encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual(state["oauthAccount"], {"x": 1})
        self.assertEqual(state["projects"], {"/other": {"a": 1}, web: {"hasTrustDialogAccepted": True}})
        self.assertIn("%s marked trusted" % web, self.io.err.getvalue())
        self.start("web")
        self.assertNotIn("trust", [next(iter(c)) for c in self.log()[-1]["changes"]])

    def test_a_session_on_a_question_is_said_with_its_attach(self):
        web = self.folder("web")
        tmux_of = self.io.tmux

        def lost(args, cwd=None):
            if args[0] == "capture-pane":
                os.remove(self.io.claude_state)    # another writer of the file took the mark away
                return 0, "Yes, I trust this folder", ""
            return tmux_of(args, cwd)
        self.io.tmux = lost
        self.assertEqual(self.start("web"), 0)
        self.assertIn("session ab12 waits on Claude Code's trust question; answer it: kit attach ab12",
                      self.io.err.getvalue())
        changes = self.log()[-1]["changes"]
        self.assertEqual(changes[-2], {"trust": web, "in": self.io.claude_state, "again": True})
        self.assertEqual(changes[-1], {"waits": "trust", "id": "ab12"})

    def test_a_first_run_screen_is_said(self):
        self.folder("web")
        self.io.answers["capture-pane"] = (0, "Choose the text style that looks best", "")
        self.assertEqual(self.start("web"), 0)
        self.assertIn("waits on Claude Code's first-run question", self.io.err.getvalue())
        self.assertEqual(len(self.calls("pause")), 1)

    def test_a_choice_of_claude_codes_own_is_said(self):
        self.folder("web")
        self.io.answers["capture-pane"] = (0, NOTICE, "")
        self.assertEqual(self.start("web"), 0)
        self.assertIn("kit start: session ab12 waits on a choice in Claude Code; answer it: kit attach ab12\n",
                      self.io.err.getvalue())

    def test_a_session_still_starting_is_looked_at_a_few_times(self):
        self.folder("web")
        self.io.answers["capture-pane"] = (0, "", "")
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(len(self.calls("pause")), start.WATCH_TRIES)
        self.assertNotIn("waits", self.io.err.getvalue())

    def test_a_session_opened_is_not_looked_at(self):
        self.folder("web")
        self.io.terminal = True
        with self.assertRaises(Replaced):
            self.start("web")
        self.assertEqual(self.calls("pause"), [])

    def test_a_claude_file_that_is_not_json_is_left(self):
        self.folder("web")
        self.put(self.io.claude_state, "not json")
        self.assertEqual(self.start("web"), 0)
        with open(self.io.claude_state, encoding="utf-8") as f:
            self.assertEqual(f.read(), "not json")
        self.assertIn("not marked trusted", self.io.err.getvalue())

    def test_a_dry_run_says_it_would_prepare(self):
        self.folder("web")
        self.io.lacking = ["claude"]
        self.assertEqual(self.start("web", "--dry-run"), 0)
        self.assertIn('would {"prepare": ["claude"]', self.io.err.getvalue())
        self.assertNotIn(("prepare",), self.io.calls)

    def test_a_dry_run_changes_nothing(self):
        self.folder("web")
        self.assertEqual(self.start("web", "--dry-run"), 0)
        doc = json.loads(self.io.out.getvalue())
        self.assertEqual((doc["id"], doc["project"]), ("ab12", "web"))
        self.assertIn("kit start --dry-run: would", self.io.err.getvalue())
        self.assertEqual(self.files(), [])
        self.assertEqual(self.calls("tmux") + self.calls("clone"), [])

    def test_a_dry_run_shows_a_token_as_its_fingerprint(self):
        self.folder("web")
        self.user({"projects": {"web": {"folder": self.home + "/web", "env": {"API_KEY": "s3cret-value"}}}})
        self.start("web", "--dry-run")
        self.assertNotIn("s3cret-value", self.io.out.getvalue() + self.io.err.getvalue())

    def test_a_value_under_any_name_is_only_its_fingerprint(self):
        """shown-every-value: the dry run and the log show the values of the kit's list alone; the session's own
        file keeps every value, and kit run gives it to the session"""
        web = self.folder("web")
        db = "postgres://kit:pa55word@db.example.org/web"
        self.user({"session": {"env": {"NOTE": "n0te-value"}},
                   "agents": {"dev": {"env": {"HOST_URL": "https://h0st.example.org"}}},
                   "projects": {"web": {"folder": web, "env": {"DATABASE_URL": db, "MCP_TIMEOUT": "9000"}}}})
        self.assertEqual(self.start("web", "--agent", "dev", "--dry-run"), 0)
        printed, shown = self.io.out.getvalue() + self.io.err.getvalue(), json.loads(self.io.out.getvalue())
        self.assertEqual(self.start("web", "--agent", "dev"), 0)
        with open(self.io.log_path, encoding="utf-8") as f:
            logged = f.read()
        for text in (printed, logged):
            for value in ("pa55word", "n0te-value", "h0st.example.org"):
                self.assertNotIn(value, text)
        record = self.log()[-1]["session"]
        for doc in (shown, record):
            for env in (doc["env"], doc["config"]["env"]):
                self.assertEqual((env["DATABASE_URL"], env["NOTE"], env["MCP_TIMEOUT"]),
                                 (plan.fingerprint(db), plan.fingerprint("n0te-value"), "9000"))
            self.assertEqual(doc["env"]["AGENT_KIT_SESSION"], doc["id"])
        kept = self.session(record["id"])["env"]
        self.assertEqual((kept["DATABASE_URL"], kept["NOTE"], kept["HOST_URL"]),
                         (db, "n0te-value", "https://h0st.example.org"))

    def test_a_broken_config_is_kept(self):
        self.folder("web")
        self.put(self.io.config, "{")
        self.assertEqual(self.start("web"), 2)
        with open(self.io.config) as f:
            self.assertEqual(f.read(), "{")
        self.assertEqual(self.files(), [".config/agent-kit/config.json"])
        self.assertEqual(self.calls("tmux"), [])

    def test_a_wrong_variable_beside_a_key_is_named_and_no_value_is_said(self):
        self.folder("web")
        self.user({"session": {"mcp_servers": {"docs": {"headers": {"Authorization": "Bearer tok_secret"}}, "db": "x"}},
                   "projects": {"web": {"env": {"TOKEN": "tok_secret", "COUNT": 5}}}})
        for args in (("web",), ("web", "--dry-run")):
            self.assertEqual(self.start(*args), 2)
        said = self.io.err.getvalue()
        self.assertEqual(said.count("session.mcp_servers: the value of db is not allowed"), 2)
        for word in ("tok_secret", "Bearer", "docs", "TOKEN"):
            self.assertNotIn(word, said)
        self.assertEqual(self.io.out.getvalue(), "")
        self.assertEqual(self.calls("tmux"), [])
        self.assertFalse(os.path.exists(self.io.log_path))

    def test_no_project_and_no_folder(self):
        self.assertEqual(self.start("web"), 2)
        self.assertIn("give owner/web to clone it", self.io.err.getvalue())
        self.assertEqual(self.files(), [])

    def test_known_takes_only_a_project_of_the_config(self):
        """kit start --known (panel-orchestrator, R11): a folder with no entry of the config and owner/name are
        refused before any write; a project of the config starts, and --known is no key of the session"""
        self.folder("web")
        api = self.folder("api")
        self.user({"version": 3, "projects": {"api": {"folder": api}}})
        before = self.files()
        for args in (["web", "--known"], ["--known", "acme/tool"], ["acme/web", "--known", "--new"]):
            self.io.calls, self.io.err = [], textio.StringIO()
            self.assertEqual(self.start(*args), 2, args)
            self.assertIn("in the config, and --known takes none other", self.io.err.getvalue())
            self.assertEqual(self.files(), before)
            self.assertEqual(self.calls("clone"), [])
            self.assertEqual([c for c in self.calls("tmux") if c[1][0] != "has-session"], [])
        self.io.err = textio.StringIO()
        self.assertEqual(self.start("api", "--known", "--dry-run"), 0)
        self.assertNotIn("--known", self.io.out.getvalue())
        self.assertEqual(self.files(), before)

    def test_the_folder_of_a_project_is_gone(self):
        self.user({"projects": {"web": {"folder": self.home + "/gone"}}})
        self.assertEqual(self.start("web"), 2)
        self.assertIn("the folder of web is not there: %s/gone" % self.home, self.io.err.getvalue())

    def test_a_folder_that_is_a_file(self):
        self.put(os.path.join(self.home, "web"), "")
        self.assertEqual(self.start("acme/web"), 2)
        self.assertEqual(self.calls("clone"), [])

    def test_another_agent(self):
        self.folder("web")
        rules = os.path.join(ROOT, "content", "plugins", "agent-kit", "system-prompt.md")
        self.user({"version": 3, "session": {"system_prompt": rules, "agent": "dev"}})
        self.assertEqual(self.start("web", "--agent", "design", "--dry-run"), 0)
        argv = json.loads(self.io.out.getvalue())["argv"]
        # started as the agent of the role's plugin, whose body is the rules and the designer's text
        self.assertEqual(plan_flag(argv, "--agent"), "design:design")
        self.assertNotIn("--system-prompt", argv)
        with open(os.path.join(ROOT, "content", "plugins", "design", "agents", "design.md"), encoding="utf-8") as f:
            text = plan.body(f.read())
        with open(rules, encoding="utf-8") as f:
            self.assertTrue(text.startswith(f.read().strip()))
        self.assertIn("You are a designer.", text)
        self.assertIn(os.path.join(ROOT, "content", "plugins", "design"), argv)
        self.assertNotIn(os.path.join(ROOT, "content", "plugins", "dev"), argv)

    def system_project(self):
        """a project of the agent system, and its key in the centre's file as the headersHelper reads it"""
        kit = self.folder("kit")
        self.user({"version": 4, "projects": {"agent-kit": {"folder": kit, "agent": "system"}}})
        key = "akm_" + "K3y0fTh3T3st" * 3
        self.put(os.path.join(self.home, ".config", "agent-kit", "centre", "system-headers.json"),
                 json.dumps({"Authorization": "Bearer " + key}))
        return kit, key

    def test_the_system_agent_s_dry_run_holds_no_key(self):
        kit, key = self.system_project()
        self.assertEqual(self.start("agent-kit", "--dry-run"), 0)
        shown = self.io.out.getvalue() + self.io.err.getvalue()
        self.assertNotIn(key, shown)
        self.assertNotIn(key[4:], shown)
        argv = json.loads(self.io.out.getvalue())["argv"]
        self.assertEqual(plan_flag(argv, "--tools"), "AskUserQuestion")
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--remote-control", argv)
        self.assertEqual(len(json.loads(plan_flag(argv, "--settings"))["permissions"]["ask"]), 9)
        self.assertFalse(os.path.exists(self.io.session_file("ab12")))

    def test_the_system_agent_s_start_holds_no_key(self):
        kit, key = self.system_project()
        self.assertEqual(self.start("agent-kit"), 0)
        doc = self.session()
        self.assertEqual((doc["folder"], doc["config"]["agent"]), (kit, "system"))
        self.assertEqual([c[1][0] for c in self.calls("tmux")], ["has-session", "new-session", "capture-pane"])
        for path in (self.io.session_file("ab12"), self.io.mcp_file("ab12"), self.io.log_path):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn(key[4:], text, path)
        with open(self.io.mcp_file("ab12"), encoding="utf-8") as f:
            server = json.load(f)["mcpServers"]["kit"]
        self.assertEqual(server["headersHelper"], "cat ~/.config/agent-kit/centre/system-headers.json")
        self.assertNotIn(key[4:], self.io.out.getvalue() + self.io.err.getvalue())

    def test_an_agent_of_the_config_over_one_of_the_kit(self):
        web = self.folder("web")
        prompt = self.put(os.path.join(self.home, "prompts", "work.md"), "Work this way.\n")
        self.user({"version": 3, "agents": {"work": {"system_prompt": "~/prompts/work.md", "agent": "dev",
                                                     "model": "opus"}},
                   "projects": {"web": {"folder": web, "agent": "work", "model": "sonnet"}}})
        self.assertEqual(self.start("web", "--high"), 0)
        doc = self.session()
        argv = doc["argv"]
        self.assertEqual((plan_flag(argv, "--model"), plan_flag(argv, "--effort")), ("sonnet", "high"))
        self.assertEqual(plan_flag(argv, "--system-prompt").split("\n\n")[0], "Work this way.")
        self.assertIn("You are a developer.", plan_flag(argv, "--system-prompt"))
        self.assertTrue(os.path.isfile(prompt))
        self.assertIn(os.path.join(ROOT, "content", "plugins", "dev"), argv)
        self.assertEqual(doc["config"]["agent"], "work")

    def test_a_machine_s_own_description_with_the_hard_window(self):
        """a start as that agent is refused with the file and the edit; a start as another agent is not"""
        web = self.folder("web")
        mine = self.put(os.path.join(self.io.own, "agents", "mine.json"), json.dumps({"context_window": 132000}))
        self.user({"projects": {"web": {"folder": web}}})
        self.assertEqual(self.start("web", "--agent", "mine"), 2)
        self.assertIn("%s.context_window is gone: compact_window in its place" % mine, self.io.err.getvalue())
        self.assertEqual(self.calls("tmux"), [])
        self.assertEqual(self.start("web", "--agent", "qa"), 0)

    def test_an_agent_there_is_not(self):
        web = self.folder("web")
        self.user({"version": 3, "agents": {"work": {}}, "projects": {"web": {"folder": web}}})
        self.assertEqual(self.start("web", "--agent", "nope"), 2)
        self.assertIn("agent: nope: no such agent; there are design, dev, dev-haiku, orchestrator, qa, spec, system, toolsmith, "
                      "trader, tutor, work, worker-dev, worker-review", self.io.err.getvalue())
        self.assertEqual(self.calls("tmux"), [])

    def test_a_prompt_s_file_that_is_missing(self):
        web = self.folder("web")
        self.user({"version": 2, "projects": {"web": {"folder": web, "system_prompt": "~/prompts/gone.md"}}})
        self.assertEqual(self.start("web"), 2)
        self.assertIn("system_prompt: ~/prompts/gone.md", self.io.err.getvalue())
        self.assertEqual(self.calls("tmux"), [])
        self.assertFalse(os.path.exists(self.io.sessions))

    def test_the_mcp_servers_file(self):
        web = self.folder("web")
        servers = {"docs": {"command": "docs-server", "env": {"DOCS_TOKEN": "tok_secret"}}}
        self.user({"version": 2, "projects": {"web": {"folder": web, "mcp_servers": servers, "mcp_strict": True}}})
        self.assertEqual(self.start("web"), 0)
        path = self.io.mcp_file("ab12")
        self.assertEqual(config.read_json(path), {"mcpServers": servers})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(plan_flag(self.session()["argv"], "--mcp-config"), path)
        for kept in (self.io.log_path, self.io.session_file("ab12")):
            with open(kept, encoding="utf-8") as f:
                self.assertNotIn("tok_secret", f.read(), kept)
        self.io.listed = "ab12 web\n"
        self.assertEqual(tmux.kill(self.io, ["ab12"]), 0)
        self.assertFalse(os.path.exists(path))
        self.assertIn({"removed": path}, self.log()[-1]["changes"])

    def test_an_agent_there_is_not_writes_no_file(self):
        self.folder("web")
        self.assertEqual(self.start("web", "--agent", "nope"), 2)
        self.assertIn("agent: nope: no such agent; there are design, dev, dev-haiku, orchestrator, qa", self.io.err.getvalue())
        self.assertEqual(self.files(), [])

    def test_a_plugin_there_is_not(self):
        self.folder("web")
        self.assertEqual(self.start("web", "--plugin", "nope"), 2)
        self.assertIn("plugins: nope: no such plugin", self.io.err.getvalue())
        self.assertEqual(self.files(), [])

    def test_a_key_of_a_parked_part(self):
        self.folder("web")
        self.assertEqual(self.start("web", "--vscode"), 2)
        self.assertEqual(self.files(), [])

    def test_an_entry_with_no_folder_takes_root_name(self):
        site = self.folder("site")
        self.user({"projects": {"site": {"agent": "dev"}}})
        self.assertEqual(self.start("site", "--dry-run"), 0)
        self.assertEqual(json.loads(self.io.out.getvalue())["folder"], site)
        self.assertEqual(self.start("site"), 0)
        self.assertEqual(self.session("cd34")["folder"], site)

    def test_a_folder_from_the_home(self):
        src = self.folder("src", "web")
        self.user({"projects": {"web": {"folder": "~/src/web"}}})
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.session()["folder"], src)
        self.assertEqual(self.calls("tmux")[-2][2], src)
        self.assertEqual(config.read_json(self.io.config)["projects"]["web"], {"folder": "~/src/web"})

    def test_the_root_of_the_projects(self):
        self.io = FakeIo(self.home, {"AGENT_KIT_ROOT": "~/src"})
        src = self.folder("src", "web")
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.session()["folder"], src)

    def test_a_second_session_of_the_project(self):
        self.folder("web")
        self.start("web")
        self.io.ids = ["ab12", "cd34"]
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.session("cd34")["project"], "web")
        self.assertEqual(self.session("ab12")["project"], "web")

    def test_an_id_that_tmux_has(self):
        self.folder("web")
        self.io.running = {"ab12"}
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.session("cd34")["id"], "cd34")

    def test_no_free_id(self):
        self.folder("web")
        self.io.running = {"ab12", "cd34", "ef56", "zz99"}
        self.assertEqual(self.start("web"), 1)
        self.assertIn("no free ID", self.io.err.getvalue())
        self.assertEqual(self.files(), [])

    def test_the_copy_of_an_older_release_is_migrated(self):
        web = self.folder("web")
        self.user({"session": {"model": "haiku"}, "projects": {"web": {"folder": web}}})
        with open(self.io.config, encoding="utf-8") as f:
            before = f.read()
        with a_later_release():
            self.assertEqual(self.start("web"), 0)
        self.assertEqual(config.read_json(self.io.config),
                         {"version": 2, "session": {"model": "sonnet"}, "projects": {"web": {"folder": web}}})
        with open(self.io.config + ".v1", encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self.session()["config"]["model"], "sonnet")
        (record,) = self.log()
        self.assertEqual([next(iter(c)) for c in record["changes"]], ["migrate", "trust", "write", "tmux"])
        self.assertEqual(record["changes"][0]["changes"], [{"version": 1, "to": 2},
                                                           {"set": "session.model", "from": "haiku", "to": "sonnet"}])

    def test_a_dry_run_shows_the_migration(self):
        web = self.folder("web")
        self.user({"session": {"model": "haiku"}, "projects": {"web": {"folder": web}}})
        with a_later_release():
            self.assertEqual(self.start("web", "--dry-run"), 0)
        self.assertIn('would {"migrate": "%s"' % self.io.config, self.io.err.getvalue())
        self.assertEqual(json.loads(self.io.out.getvalue())["config"]["model"], "sonnet")
        self.assertEqual(self.files(), [".config/agent-kit/config.json"])

    def test_a_config_of_version_4_with_the_hard_window(self):
        """the dry run shows the move and writes nothing; the start brings the file to 5 and keeps config.json.v4"""
        web = self.folder("web")
        self.user({"version": 4, "session": {"context_window": 132000},
                   "projects": {"web": {"folder": web, "context_window": None}, "api": {"folder": web,
                                                                                     "context_window": 150000}}})
        with open(self.io.config, "rb") as f:
            before = f.read()
        self.assertEqual(self.start("api", "--dry-run"), 0)
        self.assertIn('{"move": "projects.api.context_window", "to": "projects.api.compact_window", "from": 150000, '
                      '"value": 150000}', self.io.err.getvalue())
        self.assertEqual(plan_flag(json.loads(self.io.out.getvalue())["argv"], "--autocompact"), "150000")
        self.assertEqual(self.files(), [".config/agent-kit/config.json"])
        self.assertEqual(self.start("web"), 0)
        with open(self.io.config + ".v4", "rb") as f:
            self.assertEqual(f.read(), before)
        doc = config.read_json(self.io.config)
        self.assertEqual((doc["version"], doc["session"], doc["projects"]["web"]["compact_window"]),
                         (5, {"compact_window": 132000}, None))
        [sid] = [n[:-5] for n in os.listdir(self.io.sessions) if n.endswith(".json")]
        self.assertNotIn("--autocompact", self.session(sid)["argv"])
        self.assertNotIn("CLAUDE_CODE_AUTO_COMPACT_WINDOW", self.session(sid)["env"])

    def test_tmux_fails(self):
        self.folder("web")
        self.io.answers["new-session"] = (1, "", "no server")
        self.assertEqual(self.start("web"), 1)
        (record,) = self.log()
        self.assertEqual(record["error"], "kit start: tmux: no server")
        self.assertEqual(len(record["changes"]), 4)


class TheServersOfTheLayers(Home):
    """mcp-in-config: the mcp_servers of the config's layers joined by the servers' names"""
    DOCS = {"type": "http", "url": "https://docs.example/mcp"}
    BOARD = {"command": "board-server"}
    JUICE = {"command": "juice-server", "env": {"JUICE_TOKEN": "tok_secret"}}

    def started(self, doc, *keys):
        """the servers of the session ab12 of web, started with the keys under the config doc; None with no file"""
        web = self.folder("web")
        doc = dict(doc, version=2)
        doc.setdefault("projects", {}).setdefault("web", {})["folder"] = web
        self.user(doc)
        self.assertEqual(self.start("web", *keys), 0, self.io.err.getvalue())
        argv = self.session()["argv"]
        if "--mcp-config" not in argv:
            self.assertFalse(os.path.exists(self.io.mcp_file("ab12")))
            return None
        return config.read_json(plan_flag(argv, "--mcp-config"))["mcpServers"]

    def test_the_machines_and_the_projects(self):
        self.assertEqual(self.started({"session": {"mcp_servers": {"docs": self.DOCS}},
                                       "projects": {"web": {"mcp_servers": {"board": self.BOARD}}}}),
                         {"docs": self.DOCS, "board": self.BOARD})

    def test_one_name_in_two_layers(self):
        mine = dict(self.DOCS, url="https://mine.example/mcp")
        self.assertEqual(self.started({"session": {"mcp_servers": {"docs": self.DOCS}},
                                       "agents": {"design": {"mcp_servers": {"docs": mine}}}}, "--agent", "design"),
                         {"docs": mine})

    def test_an_agent_built_over_another(self):
        doc = {"agents": {"design": {"mcp_servers": {"juice": self.JUICE}},
                          "design-eco": {"agent": "design", "mcp_servers": {"board": self.BOARD}}}}
        self.assertEqual(self.started(doc, "--agent", "design-eco"), {"juice": self.JUICE, "board": self.BOARD})
        self.io.ids = ["cd34"]
        self.assertEqual(self.start("web", "--agent", "design", "--new"), 0)
        self.assertEqual(config.read_json(self.io.mcp_file("cd34"))["mcpServers"], {"juice": self.JUICE})

    def test_an_empty_object_in_a_layer(self):
        self.assertEqual(self.started({"session": {"mcp_servers": {"docs": self.DOCS}},
                                       "projects": {"web": {"mcp_servers": {}}}}), {"docs": self.DOCS})

    def test_no_server_in_any_layer(self):
        self.assertIsNone(self.started({"projects": {"web": {"mcp_servers": {}}}}))
        self.assertNotIn("--strict-mcp-config", self.session()["argv"])

    def test_another_engine(self):
        web = self.folder("web")
        self.user({"version": 2, "session": {"mcp_servers": {"docs": self.DOCS}},
                   "projects": {"web": {"folder": web, "engine": "opencode"}}})
        self.assertEqual(self.start("web"), 2)
        self.assertIn("engine: opencode does not have mcp_servers", self.io.err.getvalue())
        self.assertEqual([c for c in self.calls("tmux") if c[1][0] == "new-session"], [])


class TheDryRunsServers(Home):
    """mcp-in-config, 4.1: a dry run names the servers of Claude Code's files the session would hold beside the
    config's"""
    LINE = "kit start --dry-run: Claude Code's files hold MCP servers beside the config's: "

    def setUp(self):
        Home.setUp(self)
        self.web = self.folder("web")
        self.user({"version": 2, "projects": {"web": {"folder": self.web}}})
        self.put(self.io.claude_state, json.dumps({"mcpServers": {"juice": {"type": "http", "url": "https://j.example"}}}))

    def lines(self):
        return [line for line in self.io.err.getvalue().splitlines() if line.startswith(self.LINE)]

    def test_a_server_of_the_user_s_scope(self):
        self.put(os.path.join(self.web, ".mcp.json"), json.dumps({"mcpServers": {"repo": {"command": "r"}}}))
        self.assertEqual(self.start("web", "--dry-run"), 0)
        self.assertEqual(self.lines(), [self.LINE + "juice (user), repo (project)"])
        self.assertNotIn("j.example", self.io.err.getvalue() + self.io.out.getvalue())

    def test_a_name_of_the_config(self):
        self.user({"version": 2, "projects": {"web": {"folder": self.web, "mcp_servers": {"juice": {"command": "j"}}}}})
        self.assertEqual(self.start("web", "--dry-run"), 0)
        self.assertEqual(self.lines(), [])

    def test_a_strict_session(self):
        self.user({"version": 2, "projects": {"web": {"folder": self.web, "mcp_strict": True}}})
        self.assertEqual(self.start("web", "--dry-run"), 0)
        self.assertEqual(self.lines(), [])

    def test_a_real_start(self):
        self.assertEqual(self.start("web"), 0)
        self.assertNotIn("Claude Code's files hold", self.io.err.getvalue())

    def test_a_folder_that_is_no_project_yet(self):
        self.folder("new")
        self.assertEqual(self.start("new", "--dry-run"), 0, self.io.err.getvalue())
        self.assertEqual(self.lines(), [self.LINE + "juice (user)"])

    def test_claude_code_s_file_cannot_be_read(self):
        self.assertEqual(self.start("web", "--dry-run"), 0)
        done = self.io.out.getvalue()
        for bad in ("{not json", None):
            self.io.out, self.io.err, self.io.ids = textio.StringIO(), textio.StringIO(), ["ab12"]
            os.remove(self.io.claude_state) if os.path.isfile(self.io.claude_state) else None
            if bad is None:
                os.makedirs(self.io.claude_state)
            else:
                self.put(self.io.claude_state, bad)
            self.assertEqual(self.start("web", "--dry-run"), 0)
            self.assertEqual(self.lines(), [])
            self.assertEqual(self.io.out.getvalue(), done)


class TheProject(Home):
    def test_a_repository_to_clone(self):
        web = os.path.join(self.home, "web")
        self.assertEqual(self.start("acme/web"), 0)
        (call,) = self.calls("clone")
        self.assertEqual(call[1:3], ("acme/web", web))
        self.assertEqual(config.read_json(self.io.config)["projects"]["web"], {"folder": web, "repo": "acme/web"})
        self.assertEqual(self.session()["repo"], "acme/web")
        self.assertEqual(self.log()[0]["changes"][1], {"clone": "acme/web", "into": web})

    def test_one_project_one_repository(self):
        site = self.folder("site")
        self.user({"projects": {"site": {"folder": site, "repo": "acme/web"}}})
        self.assertEqual(self.start("acme/web"), 2)
        self.assertIn("the repository acme/web is the project site already; kit start site", self.io.err.getvalue())
        self.assertEqual(self.calls("clone"), [])
        self.assertNotIn("web", config.read_json(self.io.config)["projects"])

    def test_one_project_one_folder(self):
        web = self.folder("web")
        self.user({"projects": {"site": {"folder": web}}})
        self.assertEqual(self.start("web"), 2)
        self.assertIn("the folder %s is the project site already" % web, self.io.err.getvalue())

    def test_the_clone_has_the_machine_s_variables_only(self):
        self.io.machine = "export AGENT_KIT_MACHINE=me@box\n"
        self.start("acme/web")
        env = self.calls("clone")[0][3]
        self.assertEqual(env["AGENT_KIT_MACHINE"], "me@box")
        self.assertNotIn(plan.SESSION_VAR, env)

    def test_a_clone_that_fails(self):
        self.io.clone_rc = 128
        self.assertEqual(self.start("acme/web"), 1)
        self.assertEqual(config.read_json(self.io.config)["projects"], {})
        self.assertFalse(os.path.exists(self.io.session_file("ab12")))
        (record,) = self.log()
        self.assertIn("gh repo clone acme/web", record["error"])
        self.assertEqual([next(iter(c)) for c in record["changes"]], ["copy"])

    def test_no_github_and_no_terminal_clones_nothing(self):
        self.io.signed = False
        self.assertEqual(self.start("acme/web"), 1)
        self.assertEqual(self.calls("clone"), [])
        self.assertIn("GitHub is not signed in, and acme/web must be cloned", self.io.err.getvalue())
        self.assertIn("gh auth login", self.log()[0]["error"])

    def test_no_github_on_a_terminal_asks_the_sign_in(self):
        self.io.signed, self.io.login_works, self.io.terminal = False, True, True
        with self.assertRaises(Replaced):
            self.start("acme/web")
        self.assertEqual(len(self.calls("github_login")), 1)
        self.assertEqual(len(self.calls("clone")), 1)

    def test_github_is_not_asked_when_the_folder_is_there(self):
        self.folder("web")
        self.io.signed = False
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.calls("github"), [])
        self.assertNotIn("GitHub", self.io.err.getvalue())

    def test_the_repository_of_the_config(self):
        self.user({"projects": {"web": {"folder": self.home + "/web", "repo": "acme/web"}}})
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.calls("clone")[0][1], "acme/web")

    def test_another_repository_than_the_config_s(self):
        self.user({"projects": {"web": {"folder": self.home + "/web", "repo": "acme/web"}}})
        self.assertEqual(self.start("other/web"), 2)
        self.assertIn("has the repository acme/web", self.io.err.getvalue())

    def test_the_old_file_is_read_once(self):
        self.folder("web")
        old = self.put(os.path.join(self.io.conf, "projects", "web.env"), "MODEL=opus\nEFFORT=high\nWIN=132k\n")
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(config.read_json(self.io.config)["projects"]["web"],
                         {"folder": self.home + "/web", "compact_window": 132000})
        self.assertEqual((self.session()["config"]["model"], self.session()["config"]["compact_window"]),
                         (None, 132000))
        self.assertEqual(self.session()["argv"][self.session()["argv"].index("--autocompact") + 1], "132000")
        self.put(old, "WIN=200k\n")
        self.start("web")
        self.assertEqual(self.session("cd34")["config"]["compact_window"], 132000)
        self.assertTrue(os.path.isfile(old))

    def test_a_broken_old_file(self):
        self.folder("web")
        self.put(os.path.join(self.io.conf, "projects", "web.env"), "MODEL=$(boom)\n")
        self.assertEqual(self.start("web"), 2)
        self.assertFalse(os.path.exists(self.io.config))


GH_APP_ENV = """\
export PATH=/h/.local/bin:/k/install/bin:/usr/bin
export GIT_CONFIG_KEY_0=credential.https://github.com.helper GIT_CONFIG_VALUE_0='' \
GIT_CONFIG_KEY_1=credential.https://github.com.helper \
GIT_CONFIG_VALUE_1=\\!bash\\ /k/install/gh-app.sh\\ git-credential \
GIT_CONFIG_KEY_2=credential.https://github.com.useHttpPath GIT_CONFIG_VALUE_2=true
export GIT_CONFIG_COUNT=3 AGENT_KIT_MACHINE=me@box
"""


class TheMachine(Home):
    def test_github_as_the_app(self):
        self.folder("web")
        self.io.machine = GH_APP_ENV
        self.start("web")
        env = self.session()["env"]
        self.assertEqual(env["GIT_CONFIG_VALUE_0"], "")
        self.assertEqual(env["GIT_CONFIG_VALUE_1"], "!bash /k/install/gh-app.sh git-credential")
        self.assertEqual((env["GIT_CONFIG_COUNT"], env["AGENT_KIT_MACHINE"]), ("3", "me@box"))
        self.assertEqual(env["PATH"], "/h/.local/bin:/k/install/bin:/usr/bin")

    def test_no_key_of_the_app(self):
        self.folder("web")
        self.start("web")
        self.assertNotIn("AGENT_KIT_MACHINE", self.session()["env"])

    def test_the_script_fails(self):
        self.folder("web")
        self.io.machine = OSError("install/gh-app.sh env: exit code 1")
        self.assertEqual(self.start("web"), 0)
        self.assertIn("GitHub as the App: install/gh-app.sh env: exit code 1; the session goes on without it",
                      self.io.err.getvalue())
        self.assertNotIn("AGENT_KIT_MACHINE", self.session()["env"])

    def test_a_line_that_is_not_an_export(self):
        self.folder("web")
        self.io.machine = "export A=1\nGH_TOKEN=tok_secret\n"
        self.assertEqual(self.start("web"), 0)
        self.assertIn("line 2 of install/gh-app.sh env is not a line of export", self.io.err.getvalue())
        self.assertNotIn("tok_secret", self.io.err.getvalue())      # the line may hold the App's token
        self.io.machine = "export tok_secret\n"
        self.assertEqual(self.start("web", "--new"), 0)
        self.assertIn("line 1 of install/gh-app.sh env: word 1 is not KEY=VALUE", self.io.err.getvalue())
        self.assertNotIn("tok_secret", self.io.err.getvalue())

    @unittest.skipUnless(shutil.which("bash"), "no bash")
    def test_the_real_script_with_a_dummy_key(self):
        """install/gh-app.sh env with a key file that is no key: it only prints, and asks GitHub nothing"""
        self.put(os.path.join(self.io.conf, "app-key.pem"), "not a key\n")
        real = Io({"HOME": self.home, "PATH": "/usr/bin:/bin", "AGENT_KIT_MACHINE": "inherited",
                   "GIT_CONFIG_COUNT": "5"}, self.home)
        real.err = textio.StringIO()
        env = start._machine(real)
        self.assertEqual(real.err.getvalue(), "")
        self.assertEqual(env["GIT_CONFIG_COUNT"], "3")
        install = os.path.join(os.path.realpath(ROOT), "install")
        self.assertEqual(env["GIT_CONFIG_VALUE_1"], "!bash %s/gh-app.sh git-credential" % install)
        self.assertEqual(env["PATH"], "%s/bin:%s/.local/bin:/usr/bin:/bin" % (install, self.home))
        self.assertNotEqual(env["AGENT_KIT_MACHINE"], "inherited")


class TheEnvironment(unittest.TestCase):
    def test_the_variables_the_kit_drops(self):
        env = run.child_env({"A": "1", plan.WINDOW_VAR: "9"}, {"env": {"B": "2"}, "unset": [plan.WINDOW_VAR]})
        self.assertEqual(env, {"A": "1", "B": "2"})

    def test_git_s_settings_of_the_session(self):
        inherited = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_1": "x", "GIT_CONFIG_VALUE_1": "y", "A": "1"}
        self.assertEqual(run.child_env(inherited, {"env": {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "k"}}),
                         {"A": "1", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "k"})
        self.assertEqual(run.child_env(inherited, {"env": {}}), inherited)

    def test_the_programs_of_the_home_folder_are_on_the_sessions_path(self):
        self.assertEqual(run.with_bin({"PATH": "/usr/bin:/bin"}, "/h")["PATH"], "/h/.local/bin:/usr/bin:/bin")
        self.assertEqual(run.with_bin({}, "/h")["PATH"], "/h/.local/bin:/usr/local/bin:/usr/bin:/bin")
        there = {"PATH": "/usr/bin:/h/.local/bin"}
        self.assertIs(run.with_bin(there, "/h"), there)


class TheRun(Home):
    def write(self, **over):
        doc = dict({"id": "ab12", "project": "web", "folder": "/h/web", "env": {"B": "2"}, "unset": ["A"],
                    "argv": ["claude", "--model", "haiku"]}, **over)
        config.write(self.io.session_file("ab12"), doc)

    def test_the_session_s_config_into_claude(self):
        self.write()
        self.io.environ = {"A": "1", "C": "3"}
        with self.assertRaises(Replaced):
            run.run(self.io, ["ab12"])
        self.assertEqual(self.io.calls, [("chdir", "/h/web"), ("exec", ["claude", "--model", "haiku"],
                                                               run.with_bin({"B": "2", "C": "3"}, self.io.home))])

    def test_not_an_id(self):
        for args in ([], ["AB12"], ["ab12", "x"], ["../x"]):
            self.assertEqual(run.run(self.io, args), 2, args)
        self.assertEqual(self.io.calls, [])

    def test_no_config_of_the_session(self):
        self.assertEqual(run.run(self.io, ["ab12"]), 1)
        self.assertIn("kit run ab12: ", self.io.err.getvalue())
        self.assertEqual(self.calls("wait"), [])

    def test_the_window_stays_open_on_an_error(self):
        self.io.terminal = True
        self.write(id="cd34")
        self.assertEqual(run.run(self.io, ["ab12"]), 1)
        self.assertIn("the config of the session 'cd34'", self.io.err.getvalue())
        self.assertEqual(self.calls("wait"), [("wait",)])

    def test_a_config_that_is_not_a_session(self):
        for over in ({"argv": []}, {"argv": "claude"}, {"env": {"A": 1}}, {"folder": None}):
            self.write(**over)
            self.assertEqual(run.run(self.io, ["ab12"]), 1, over)
        self.assertEqual(self.calls("exec"), [])


class TheSessions(Home):
    LISTED = "ab12 web\nmain \nlong-name api\ncd34 api\n"

    def test_list(self):
        self.io.listed = self.LISTED
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertEqual(self.io.out.getvalue(), "ID     PROJECT\nab12   web\ncd34   api\nopen one: kit attach ID\n")
        self.assertEqual(self.calls("tmux")[-1][1],
                         ["list-sessions", "-F", "#{session_name} #{@agent-kit}", "-f", "#{@agent-kit}"])

    def test_list_removes_the_config_of_a_gone_session(self):
        self.io.listed = self.LISTED
        for sid in ("ab12", "gone", "new1"):
            self.put(self.io.session_file(sid), "{}")
        self.put(self.io.mcp_file("gone"), "{}")
        old = time.time() - 3600
        for path in (self.io.session_file("ab12"), self.io.session_file("gone")):
            os.utime(path, (old, old))
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertTrue(os.path.exists(self.io.session_file("ab12")))      # running
        self.assertTrue(os.path.exists(self.io.session_file("new1")))      # a start on its way
        self.assertFalse(os.path.exists(self.io.session_file("gone")))
        self.assertFalse(os.path.exists(self.io.mcp_file("gone")))
        (record,) = self.log()
        self.assertEqual(record["changes"], [{"removed": self.io.session_file("gone")},
                                             {"removed": self.io.mcp_file("gone")}])

    def test_list_keeps_the_configs_when_tmux_fails(self):
        self.io.answers["list-sessions"] = (1, "", "permission denied")
        self.io.tmux = lambda args, cwd=None: (1, "", "permission denied")
        self.put(self.io.session_file("gone"), "{}")
        old = time.time() - 3600
        os.utime(self.io.session_file("gone"), (old, old))
        tmux.list_sessions(self.io, [])
        self.assertTrue(os.path.exists(self.io.session_file("gone")))
        tmux.sweep(FakeIo(self.home))                                   # no server: every session is gone
        self.assertFalse(os.path.exists(self.io.session_file("gone")))

    def test_list_with_no_server(self):
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertEqual(self.io.out.getvalue(), "no session is running; start one: kit start PROJECT\n")

    def test_attach(self):
        self.io.listed = self.LISTED
        with self.assertRaises(Replaced):
            tmux.attach(self.io, ["cd34"])
        self.assertEqual(self.calls("exec")[0][1], ["tmux", "attach-session", "-t", "=cd34"])

    def test_attach_inside_tmux(self):
        self.io = FakeIo(self.home, {"TMUX": "/tmp/x,1,0"})
        self.io.listed = self.LISTED
        self.assertEqual(tmux.attach(self.io, ["ab12"]), 0)
        self.assertEqual(self.calls("tmux")[-1][1], ["switch-client", "-t", "=ab12"])

    def test_a_session_that_is_not_the_kit_s(self):
        self.io.listed = self.LISTED
        for args in (["main"], ["zz99"], []):
            self.assertEqual(tmux.attach(self.io, args), 2)
            self.assertEqual(tmux.kill(self.io, args), 2)
        self.assertEqual(self.calls("exec"), [])
        self.assertEqual([c for c in self.calls("tmux") if c[1][0] == "kill-session"], [])

    def test_kill(self):
        self.io.listed = self.LISTED
        self.put(self.io.session_file("ab12"), "{}")
        self.assertEqual(tmux.kill(self.io, ["ab12"]), 0)
        self.assertEqual(self.io.out.getvalue(), "stopped ab12\n")
        self.assertEqual(self.calls("tmux")[-1][1], ["kill-session", "-t", "=ab12"])
        self.assertFalse(os.path.exists(self.io.session_file("ab12")))
        (record,) = self.log()
        self.assertEqual(record["changes"], [{"stopped": "ab12"}, {"removed": self.io.session_file("ab12")}])

    def test_kill_fails(self):
        self.io.listed = self.LISTED
        self.io.answers["kill-session"] = (1, "", "can't find session")
        self.put(self.io.session_file("ab12"), "{}")
        self.assertEqual(tmux.kill(self.io, ["ab12"]), 1)
        self.assertTrue(os.path.exists(self.io.session_file("ab12")))

    def test_a_start_inside_tmux(self):
        self.io = FakeIo(self.home, {"TMUX": "/tmp/x,1,0"})
        self.folder("web")
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.calls("tmux")[-1][1], ["switch-client", "-t", "=ab12"])

    def test_a_start_on_a_terminal(self):
        self.folder("web")
        self.io.terminal = True
        with self.assertRaises(Replaced):
            self.start("web")
        self.assertEqual(self.calls("exec")[0][1], ["tmux", "attach-session", "-t", "=ab12"])


class TheAutostart(Home):
    def projects(self, **autostart):
        """a config with a folder for each project, and its autostart field when it is given"""
        entries = {}
        for name, value in autostart.items():
            entries[name] = {"folder": self.folder(name)}
            if value is not None:
                entries[name]["autostart"] = value
        self.user({"projects": entries})

    def autostart(self, *args):
        return autostart.autostart(self.io, list(args))

    @staticmethod
    def read_bytes(path):
        with open(path, "rb") as f:
            return f.read()

    def test_the_projects_with_autostart(self):
        self.projects(web=True, api=True, docs=False, old=None)
        self.io.terminal = True                  # a start of autostart opens nothing, even on a terminal
        self.assertEqual(self.autostart(), 0)
        news = [c[1] for c in self.calls("tmux") if c[1][0] == "new-session"]
        self.assertEqual([w[3] for w in news], ["ab12", "cd34"])
        self.assertEqual([w[-1] for w in news], ["api", "web"])
        self.assertEqual(self.calls("exec"), [])
        out = self.io.out.getvalue()
        self.assertIn("kit autostart: api\nstarted ab12; open it: kit attach ab12\n", out)
        self.assertNotIn("docs", out)
        last = dict(self.log()[-1])
        last.pop("time")
        self.assertEqual(last, {"command": "autostart", "started": ["api", "web"], "running": {}, "failed": []})
        self.assertEqual([r["command"] for r in self.log()], ["start", "start", "autostart"])

    def test_a_project_already_running(self):
        self.projects(web=True, api=True)
        self.io.listed = "zz11 web\nmain \n"
        self.assertEqual(self.autostart(), 0)
        news = [c[1] for c in self.calls("tmux") if c[1][0] == "new-session"]
        self.assertEqual([w[-1] for w in news], ["api"])
        self.assertIn("kit autostart: web: already running, kit attach zz11\n", self.io.out.getvalue())
        self.assertEqual(self.log()[-1]["running"], {"web": "zz11"})

    def test_a_session_for_each_agent_named(self):
        self.projects(web=["dev", "design"], api=["dev"])
        for name in ("web", "api"):                 # each folder has a conversation: a start continues it
            self.put(os.path.join(self.home, ".claude", "projects",
                                  re.sub(r"[^A-Za-z0-9]", "-", self.folder(name)), "c.jsonl"), "{}")
        self.io.ids = ["ab12", "cd34", "ef56"]
        self.assertEqual(self.autostart(), 0)
        docs = [config.read_json(self.io.session_file(i)) for i in ("ab12", "cd34", "ef56")]
        self.assertEqual([(d["project"], d["config"]["agent"]) for d in docs],
                         [("api", "dev"), ("web", "dev"), ("web", "design")])
        # the agent is in the name, so the two of web are told apart
        self.assertEqual([plan_flag(d["argv"], "--name") for d in docs],
                         ["api-ab12-dev", "web-cd34-dev", "web-ef56-design"])
        # one agent continues the folder's conversation; of two, each begins its own: the last may be the other's
        self.assertEqual([d["keys"] for d in docs], [["--agent", "dev"], ["--agent", "dev", "--new"],
                                                     ["--agent", "design", "--new"]])
        self.assertEqual(["--continue" in d["argv"] for d in docs], [True, False, False])
        self.assertEqual(self.log()[-1]["started"], ["api as dev", "web as dev", "web as design"])
        # only the second agent of web is running: the first is started again, with --new too
        self.io.listed = "ef56 web\nab12 api\n"
        self.io.ids = ["gh78"]
        self.assertEqual(self.autostart(), 0)
        self.assertEqual(self.log()[-1]["running"], {"api as dev": "ab12", "web as design": "ef56"})
        self.assertEqual(self.log()[-1]["started"], ["web as dev"])
        self.assertNotIn("--continue", config.read_json(self.io.session_file("gh78"))["argv"])

    def test_a_dry_run_of_a_list(self):
        self.projects(web=["dev", "design"])
        before = self.files()
        self.assertEqual(self.autostart("--dry-run"), 0)
        self.assertEqual(self.files(), before)
        self.assertIn("kit autostart: web as design\n", self.io.out.getvalue())

    def test_a_wrong_list_of_agents(self):
        for wrong in ([], ["dev", "dev"], ["a b"], [1], [["a"]], [{"a": 1}, "x"]):
            self.user({"projects": {"web": {"folder": "~/web", "autostart": wrong}}})
            self.assertEqual(self.autostart(), 2, wrong)

    def test_inside_tmux_there_is_no_switch(self):
        self.io = FakeIo(self.home, {"TMUX": "/tmp/x,1,0"})
        self.projects(web=True)
        self.assertEqual(self.autostart(), 0)
        self.assertEqual([c for c in self.calls("tmux") if c[1][0] == "switch-client"], [])

    def test_a_start_that_fails(self):
        self.projects(web=True, api=True)
        self.io.answers["new-session"] = (1, "", "server exited unexpectedly")
        self.assertEqual(self.autostart(), 1)
        self.assertEqual(self.log()[-1]["failed"], ["api", "web"])
        self.assertIn("kit autostart: api: not started (exit code 1)", self.io.err.getvalue())

    def test_the_list_of_each_project(self):
        self.projects(web=True, api=["dev", "design"], docs=None)
        self.assertEqual(self.autostart("list"), 0)
        self.assertEqual(self.io.out.getvalue(), "api   on, as dev, design\ndocs  off\nweb   on\n")
        self.io.out.truncate(0), self.io.out.seek(0)
        self.assertEqual(self.autostart("list", "--json"), 0)
        got = json.loads(self.io.out.getvalue())
        self.assertEqual(got["projects"], [{"project": "api", "autostart": ["dev", "design"]},
                                           {"project": "docs", "autostart": False}, {"project": "web", "autostart": True}])
        self.assertIn("dev", got["agents"])
        self.assertEqual(self.calls("tmux"), [])      # a list starts nothing

    def test_a_list_with_no_config(self):
        self.assertEqual(self.autostart("list", "--json"), 0)
        self.assertEqual(json.loads(self.io.out.getvalue())["projects"], [])
        self.assertEqual(self.autostart("list", "--all"), 2)
        self.assertIn("usage: kit autostart", self.io.err.getvalue())

    def test_on_and_off(self):
        self.projects(web=None, api=None)
        self.assertEqual(self.autostart("on", "web"), 0)
        self.assertEqual(self.autostart("on", "api", "dev", "design"), 0)
        doc = config.read_json(self.io.config)
        self.assertEqual(doc["projects"]["web"]["autostart"], True)
        self.assertEqual(doc["projects"]["api"]["autostart"], ["dev", "design"])
        self.assertIn("kit autostart: api: on, as dev, design\n", self.io.out.getvalue())
        self.assertEqual(stat.S_IMODE(os.stat(self.io.config).st_mode), 0o600)
        self.assertEqual(self.autostart("off", "api"), 0)
        self.assertNotIn("autostart", config.read_json(self.io.config)["projects"]["api"])
        self.assertIn("kit autostart: api: off\n", self.io.out.getvalue())
        records = [r for r in self.log() if r["command"] == "autostart"]
        self.assertEqual([(r["project"], r["autostart"]) for r in records],
                         [("web", True), ("api", ["dev", "design"]), ("api", False)])
        # the file of the first version was brought to the kit's, as a start brings it, and the old one kept
        self.assertEqual(records[0]["changes"][0]["migrate"], self.io.config)
        self.assertNotIn("changes", records[1])
        self.assertTrue(os.path.exists(config.KEPT % (self.io.config, 1)))
        self.assertEqual(self.calls("tmux"), [])      # setting it starts nothing

    def test_on_and_off_refused(self):
        self.projects(web=None)
        before = self.read_bytes(self.io.config)
        for args in (["on", "gone"], ["off", "gone"], ["on", "web", "nobody"], ["on", "web", "dev", "dev"],
                     ["off", "web", "dev"], ["on"], ["off"]):
            self.assertEqual(self.autostart(*args), 2, args)
        self.assertEqual(self.read_bytes(self.io.config), before)
        err = self.io.err.getvalue()
        self.assertIn("kit autostart: no project gone in %s; kit start gone adds it" % self.io.config, err)
        self.assertIn("agent: nobody: no such agent", err)
        self.assertIn("an agent named twice", err)
        self.assertIn("usage: kit autostart", err)
        self.assertFalse(os.path.exists(config.KEPT % (self.io.config, 1)))   # a refusal migrates nothing

    def test_on_with_no_config(self):
        self.assertEqual(self.autostart("on", "web"), 2)
        self.assertFalse(os.path.exists(self.io.config))
        self.assertIn("no config", self.io.err.getvalue())

    def test_a_dry_run_changes_nothing(self):
        self.projects(web=True)
        before = self.files()
        self.assertEqual(self.autostart("--dry-run"), 0)
        self.assertEqual(self.files(), before)
        self.assertIn('kit start --dry-run: would {"tmux"', self.io.err.getvalue())
        self.assertEqual([c for c in self.calls("tmux") if c[1][0] == "new-session"], [])

    def test_no_config_and_no_project(self):
        self.assertEqual(self.autostart(), 0)
        self.assertIn("nothing to start", self.io.out.getvalue())
        self.assertFalse(os.path.lexists(self.io.config))
        self.projects(docs=False)
        self.assertEqual(self.autostart(), 0)
        self.assertIn('no project has "autostart": true', self.io.out.getvalue())

    def test_a_wrong_config_or_option(self):
        self.user({"projects": {"web": {"folder": "~/web", "autostart": "yes"}}})
        self.assertEqual(self.autostart(), 2)
        self.assertIn("error", self.log()[-1])
        self.assertEqual(self.autostart("--force"), 2)
        self.assertIn("kit autostart: unknown option --force", self.io.err.getvalue())
        self.assertEqual([c for c in self.calls("tmux") if c[1][0] == "new-session"], [])


class TheCommand(Home):
    def main(self, *argv):
        return cli.main(list(argv), self.io)

    def test_help(self):
        for argv in ((), ("help",), ("--help",), ("-h",)):
            self.io.out = textio.StringIO()
            self.assertEqual(self.main(*argv), 0)
            self.assertTrue(self.io.out.getvalue().startswith("usage: kit COMMAND"))

    def test_the_old_command(self):
        self.assertEqual(self.main("new", "web"), 2)
        self.assertIn("kit start PROJECT", self.io.err.getvalue())
        self.assertEqual(self.io.calls, [])

    def test_parked_and_unknown_commands(self):
        for cmd in ("killall", "nope"):
            self.assertEqual(self.main(cmd), 2, cmd)
        self.assertIn("kit: unknown command nope", self.io.err.getvalue())
        self.assertEqual(self.io.calls, [])

    def test_setup_is_the_set_up_with_no_start(self):
        with self.assertRaises(Replaced):
            self.main("setup", "--no-update")
        argv = self.calls("exec")[0][1]
        self.assertEqual(argv, ["bash", os.path.join(ROOT, "install", "setup.sh"), "--no-start", "--no-update"])
        self.assertTrue(os.path.isfile(argv[1]))

    def test_update_is_the_update_s_own_script_and_takes_no_word(self):
        with self.assertRaises(Replaced):
            self.main("update")
        argv = self.calls("exec")[0][1]
        self.assertEqual(argv, ["bash", os.path.join(ROOT, "install", "update.sh")])
        self.assertTrue(os.path.isfile(argv[1]))
        self.assertEqual(self.main("update", "now"), 2)

    def test_dashboard_is_the_dashboard_s_own_program_on_the_tailscale_address(self):
        with self.assertRaises(Replaced):
            self.main("dashboard", "--port", "9001")
        argv = self.calls("exec")[0][1]
        self.assertEqual(argv[1:], ["-I", os.path.join(ROOT, "dashboard", "dash.py"), "--bind", "tailscale",
                                    "--port", "9001"])
        self.assertTrue(os.path.isfile(argv[2]))

    def test_centre_is_the_centre_s_own_program_on_the_tailscale_address(self):
        for words, given in ((["--port", "9002"], ["--bind", "tailscale", "--port", "9002"]),
                             (["--bind", "127.0.0.1"], ["--bind", "127.0.0.1"]),
                             (["mcp-key", "list"], ["mcp-key", "list"])):
            self.io.calls = []
            with self.assertRaises(Replaced):
                self.main("centre", *words)
            argv = self.calls("exec")[0][1]
            self.assertEqual(argv[1:], ["-I", os.path.join(ROOT, "centre", "centre.py")] + given)
            self.assertTrue(os.path.isfile(argv[2]))

    def test_the_commands(self):
        self.assertEqual(self.main("list"), 0)
        self.assertEqual(self.main("start"), 2)
        self.assertIn("the project's name is missing", self.io.err.getvalue())

    def test_the_usage_names_each_key(self):
        self.main("help")
        for k in plan.MODELS + plan.EFFORTS:
            self.assertIn("--" + k, self.io.out.getvalue())
        self.assertNotIn("--window", self.io.out.getvalue())

    def test_the_help_of_one_command(self):
        self.assertEqual(self.main("help", "restart"), 0)
        self.assertTrue(self.io.out.getvalue().startswith("kit restart ID [KEYS]\n"))
        self.assertEqual(self.main("help", "nope"), 2)
        self.assertIn("kit help: no command nope\nusage: kit COMMAND", self.io.err.getvalue())

    def test_each_command_of_the_usage_has_its_help(self):
        named = set(re.findall(r"^  kit ([a-z]+)", cli.USAGE, re.M))
        self.assertEqual(named | {"help"}, set(cli.HELP))
        self.assertEqual(sorted(set(cli.HELP) - set(cli.COMMANDS)), ["help"])
        for name, text in cli.HELP.items():
            self.assertTrue(text.startswith("kit %s" % name), name)

    def test_the_help_of_start_names_each_agent(self):
        text = " ".join(cli.HELP["start"].split())
        for n in sorted(os.listdir(os.path.join(ROOT, "content", "agents"))):
            if n.endswith(".json"):
                self.assertRegex(text, r"[ ,]%s[,. ]" % re.escape(n[:-5]), n)

    def test_the_help_fits_a_console_of_80_columns(self):
        for name, text in dict(cli.HELP, usage=cli.USAGE).items():
            for line in text.splitlines():
                self.assertLessEqual(len(line), 80, "%s: %s" % (name, line))

    def test_the_window_s_key_is_gone(self):
        self.assertEqual(self.main("start", "web", "--window", "132k"), 2)
        self.assertIn("--window is gone; --compact N in its place", self.io.err.getvalue())
        self.assertEqual(self.io.calls, [])


class TheRestart(Home):
    """kit restart: the session ab12 of web started anew in its own tmux session"""

    def begun(self, *keys, user=None):
        """the session ab12 of the project web started with the keys, listed by tmux with the pane it runs in; the
        folder has a conversation"""
        web = self.web = self.folder("web")
        self.put(os.path.join(self.home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", web), "c.jsonl"), "{}")
        if user is not None:
            self.user(user(web))
        self.assertEqual(self.start("web", *keys), 0)
        self.io.listed = "ab12 web\nmain \n"
        self.io.answers["list-panes"] = (0, "%%7 %s -I %s run ab12\n%%8 bash\n" % (self.io.python, self.io.main), "")
        self.io.calls, self.io.out, self.io.err = [], textio.StringIO(), textio.StringIO()
        return web

    def restart(self, *args):
        return start.restart(self.io, list(args))

    def words(self, word):
        return [c[1] for c in self.calls("tmux") if c[1][0] == word]

    def test_the_session_is_started_anew_in_its_own_tmux_session(self):
        self.begun("--opus")
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(self.io.out.getvalue(), "restarted ab12; open it: kit attach ab12\n")
        self.assertEqual(self.words("respawn-pane"),
                         [["respawn-pane", "-k", "-t", "%7", self.io.python, "-I", self.io.main, "run", "ab12"]])
        self.assertEqual(self.words("kill-session") + self.words("new-session") + self.words("switch-client"), [])
        self.assertEqual(self.session()["keys"], ["--opus"])
        self.assertIn("--continue", self.session()["argv"])
        self.assertEqual(sorted(os.listdir(self.io.sessions)), ["ab12.json"])
        record = self.log()[-1]
        self.assertEqual((record["command"], record["id"], record["project"]), ("restart", "ab12", "web"))
        self.assertIn({"write": self.io.session_file("ab12"), "content": "session"}, record["changes"])

    def test_the_config_of_now_and_the_keys_of_then(self):
        web = self.begun("--opus")
        self.assertEqual(plan_flag(self.session()["argv"], "--model"), "opus")
        self.user({"version": 2, "projects": {"web": {"folder": web, "effort": "low"}}})
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual((plan_flag(self.session()["argv"], "--model"), plan_flag(self.session()["argv"], "--effort")),
                         ("opus", "low"))

    def test_keys_after_the_keys_of_the_start(self):
        self.begun("--opus", "--agent", "qa")
        self.assertEqual(self.restart("ab12", "--sonnet"), 0)
        self.assertEqual(self.session()["keys"], ["--opus", "--agent", "qa", "--sonnet"])
        self.assertEqual(plan_flag(self.session()["argv"], "--model"), "sonnet")
        self.assertEqual(self.session()["config"]["agent"], "qa")

    def process(self, pid, cid, kept=True, base=None, chats=None, **fields):
        """the tmux pane's process, and Claude Code's file of it with the conversation cid, as 2.1.337 writes it
        (fields over it); its .jsonl in the folder's conversations, or in CHATS, when kept"""
        base = base or os.path.join(self.home, ".claude")
        self.io.answers["display-message"] = (0, "%d\n" % pid, "")
        doc = dict({"pid": pid, "sessionId": cid, "cwd": self.web, "tmux": "ab12:@0.%7", "status": "idle"}, **fields)
        self.put(os.path.join(base, "sessions", "%d.json" % pid), json.dumps(doc))
        if kept:
            self.put(os.path.join(base, "projects", chats or re.sub(r"[^A-Za-z0-9]", "-", self.web), cid + ".jsonl"),
                     "{}")

    def goes_on(self):
        """--resume ID, or --continue, of the session's command line"""
        argv = self.session()["argv"]
        return plan_flag(argv, "--resume") if "--resume" in argv else "--continue" if "--continue" in argv else None

    def test_the_conversation_the_session_is_in_goes_on(self):
        """two sessions of one folder: each goes on with its own, not the folder's last"""
        cid = "5ecec735-0000-4000-8000-000000000001"
        self.begun()
        self.process(4242, cid)
        self.assertEqual(self.restart("ab12"), 0)
        argv = self.session()["argv"]
        self.assertEqual((plan_flag(argv, "--resume"), "--continue" in argv), (cid, False))
        self.assertIn(["display-message", "-p", "-t", "%7", "#{pane_pid}"], self.words("display-message"))
        self.assertEqual(self.restart("ab12", "--new"), 0)              # --new begins another
        argv = self.session()["argv"]
        self.assertEqual(("--resume" in argv, "--continue" in argv), (False, False))

    def test_the_folders_last_conversation_when_the_process_is_not_the_sessions(self):
        """a file of the process left by one that ended, whose PID came again, or one of another folder or pane"""
        cid = "5ecec735-0000-4000-8000-000000000001"
        self.begun()
        for pid, fields in ((4250, {"cwd": "/elsewhere"}), (4251, {"cwd": None}), (4252, {"cwd": 7}),
                            (4253, {"tmux": "cd34:@1.%8"}), (4254, {"tmux": 7}), (4255, {"sessionId": 7}),
                            (4256, {"sessionId": ["x"]})):
            self.process(pid, cid, **fields)
            self.assertEqual(self.restart("ab12"), 0)
            self.assertEqual(self.goes_on(), "--continue", fields)
        self.process(4257, cid, tmux=None)                             # no pane named: the folder decides
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(self.goes_on(), cid)
        for answer in ((1, "", "can't find pane"), (0, "\u00b2\n", "")):     # tmux does not say
            self.io.answers["display-message"] = answer
            self.assertEqual(self.restart("ab12"), 0)
            self.assertEqual(self.goes_on(), "--continue")

    def test_the_conversation_must_be_the_folders(self):
        """--resume finds a conversation from its folder: one of another folder's is not given"""
        cid = "5ecec735-0000-4000-8000-000000000002"
        self.begun()
        self.process(4260, cid, chats="-other-folder")
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(self.goes_on(), "--continue")

    def test_claude_codes_folder_of_the_environment(self):
        cid = "5ecec735-0000-4000-8000-000000000003"
        self.begun()
        base = os.path.join(self.home, "claude-config")
        self.io.environ["CLAUDE_CONFIG_DIR"] = base
        self.process(4261, cid)                                         # in ~/.claude: not read
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(self.goes_on(), None)                         # nor its conversations: none in base
        self.process(4262, cid, base=base)
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(self.goes_on(), cid)

    def test_the_folders_last_conversation_when_the_process_does_not_say(self):
        self.begun()
        for pid, cid, kept in ((4242, "5ecec735-0000-4000-8000-000000000001", False),     # its .jsonl gone
                               (4243, "not-an-id", True)):
            self.process(pid, cid, kept)
            self.assertEqual(self.restart("ab12"), 0)
            self.assertEqual(("--resume" in self.session()["argv"], "--continue" in self.session()["argv"]),
                             (False, True))
        self.io.answers["display-message"] = (0, "4244\n", "")             # no file of the process
        self.assertEqual(self.restart("ab12"), 0)
        self.assertIn("--continue", self.session()["argv"])
        for pid, text in ((4246, "[4246]"), (4247, "{not json"), (4248, '"text"')):     # no object
            self.io.answers["display-message"] = (0, "%d\n" % pid, "")
            self.put(os.path.join(self.home, ".claude", "sessions", "%d.json" % pid), text)
            self.assertEqual(self.restart("ab12"), 0)
            self.assertIn("--continue", self.session()["argv"])
        self.process(4245, "5ecec735-0000-4000-8000-000000000001")
        with open(os.path.join(self.home, ".claude", "sessions", "4245.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"pid": 1, "sessionId": "5ecec735-0000-4000-8000-000000000001"}))   # another's
        self.assertEqual(self.restart("ab12"), 0)
        self.assertIn("--continue", self.session()["argv"])

    def test_a_new_conversation_of_the_start_is_not_begun_again(self):
        self.begun("--new")
        self.assertNotIn("--continue", self.session()["argv"])
        self.assertEqual(self.restart("ab12"), 0)
        self.assertIn("--continue", self.session()["argv"])
        self.assertEqual(self.session()["keys"], [])
        self.assertEqual(self.restart("ab12", "--new"), 0)
        self.assertNotIn("--continue", self.session()["argv"])

    def test_by_the_name_of_a_project_with_one_session(self):
        self.begun()
        self.assertEqual(self.restart("web"), 0)
        self.assertEqual(len(self.words("respawn-pane")), 1)
        self.io.listed = "ab12 web\ncd34 web\n"
        self.assertEqual(self.restart("web"), 2)
        self.assertIn("kit restart: web has 2 sessions (ab12, cd34); give the ID of one", self.io.err.getvalue())
        self.assertEqual(len(self.words("respawn-pane")), 1)

    def test_a_session_that_is_not_the_kit_s(self):
        self.begun()
        for args in (("main",), ("zz99",), ()):
            self.assertEqual(self.restart(*args), 2, args)
        self.assertIn("kit restart: no session zz99 of the kit (kit list)", self.io.err.getvalue())
        self.assertEqual(self.words("respawn-pane"), [])

    def test_a_wrong_config_or_key_leaves_the_session_as_it_is(self):
        web = self.begun()
        before = self.session()
        self.assertEqual(self.restart("ab12", "--nope"), 2)
        self.assertEqual(self.restart("ab12", "--window", "132k"), 2)
        self.assertEqual(self.restart("ab12", "--compact", "50k"), 2)
        self.assertEqual(self.io.err.getvalue().splitlines(), [
            "kit restart: unknown option --nope",
            "kit restart: --window is gone; --compact N in its place: the size the session compacts at",
            "kit restart: --compact 50k: a number of tokens from 100000 to 99999999, like 132k or 132000, or default"])
        self.user({"version": 2, "projects": {"web": {"folder": web, "effort": 5}}})
        self.assertEqual(self.restart("ab12"), 2)
        self.assertIn("effort: 5 is not allowed", self.io.err.getvalue())
        self.assertEqual(self.words("respawn-pane"), [])
        self.assertEqual(self.session(), before)

    def test_a_session_s_file_with_no_keys(self):
        self.begun()
        for text in ("{}", "[]", "not json", json.dumps({"id": "ab12", "project": "api", "keys": []})):
            self.put(self.io.session_file("ab12"), text)
            self.assertEqual(self.restart("ab12"), 1, text)
        self.assertIn("stop it and start it: kit kill ab12, then kit start web", self.io.err.getvalue())
        self.assertEqual(self.words("respawn-pane"), [])

    def test_a_session_started_with_the_window_s_key(self):
        """a session of the kit before the key was gone: its size goes on as --compact; a window under the least
        size of --compact has no key in its place, and the session is left"""
        self.begun()
        before = self.session()
        self.put(self.io.session_file("ab12"), json.dumps(dict(before, keys=["--opus", "--window", "132k"])))
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(self.session()["keys"], ["--opus", "--compact", "132k"])
        self.assertEqual(plan_flag(self.session()["argv"], "--autocompact"), "132000")
        self.put(self.io.session_file("ab12"), json.dumps(dict(before, keys=["--window", "default", "--new"])))
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(self.session()["keys"], ["--compact", "default"])
        for key, small in (("--window", "80k"), ("--window", "99999"), ("--compact", "50k")):
            self.put(self.io.session_file("ab12"), json.dumps(dict(before, keys=[key, small])))
            self.assertEqual(self.restart("ab12"), 1)
            self.assertIn("kit restart: ab12 was started with %s %s, and --compact takes 100000 at least; "
                          "stop it and start it: kit kill ab12, then kit start web\n" % (key, small),
                          self.io.err.getvalue())
            self.assertEqual(self.session()["keys"], [key, small])
        self.assertEqual(len(self.words("respawn-pane")), 2)

    def test_of_several_keys_of_the_size_the_last_is_the_session_s(self):
        """as in a start: a small window that a later key took the place of does not stop the restart"""
        self.begun()
        before = self.session()
        for keys, kept in ((["--window", "50k", "--opus", "--compact", "200k"], ["--opus", "--compact", "200k"]),
                           (["--window", "50k", "--window", "132k"], ["--compact", "132k"]),
                           (["--compact", "200k", "--window", "default"], ["--compact", "default"])):
            self.put(self.io.session_file("ab12"), json.dumps(dict(before, keys=keys)))
            self.assertEqual(self.restart("ab12"), 0, keys)
            self.assertEqual(self.session()["keys"], kept)
        self.put(self.io.session_file("ab12"), json.dumps(dict(before, keys=["--compact", "200k", "--window", "50k"])))
        self.assertEqual(self.restart("ab12"), 1)
        self.assertIn("ab12 was started with --window 50k", self.io.err.getvalue())
        # a key of the restart is after the kept ones, and wins
        self.put(self.io.session_file("ab12"), json.dumps(dict(before, keys=["--window", "132k"])))
        self.assertEqual(self.restart("ab12", "--compact", "300k"), 0)
        self.assertEqual(plan_flag(self.session()["argv"], "--autocompact"), "300000")

    def test_a_question_of_claude_code_is_said_by_the_restart(self):
        self.begun()
        self.io.answers["capture-pane"] = (0, "Choose the text style that looks best", "")
        self.assertEqual(self.restart("ab12"), 0)
        self.assertIn("kit restart: session ab12 waits on Claude Code's first-run question; answer it: "
                      "kit attach ab12", self.io.err.getvalue())

    def test_a_value_that_looks_like_a_key(self):
        self.assertEqual(start._again(["--plugin", "--new", "--new", "--agent", "--window", "--sonnet"], "ab12"),
                         ["--plugin", "--new", "--agent", "--window", "--sonnet"])

    def test_a_machine_that_is_not_ready_and_cannot_be_prepared(self):
        self.begun()
        before = self.session()
        self.io.lacking, self.io.prepare_rc = ["claude"], 1
        self.assertEqual(self.restart("ab12"), 1)
        self.assertEqual(self.words("respawn-pane"), [])
        self.assertEqual(self.session(), before)

    def test_a_pane_the_person_opened_is_not_taken(self):
        self.begun()
        before = self.session()
        self.io.answers["list-panes"] = (0, "%8 bash\n", "")
        self.assertEqual(self.restart("ab12", "--dry-run"), 1)
        self.assertEqual(self.restart("ab12"), 1)
        self.assertIn("has no pane that runs the kit's command", self.io.err.getvalue())
        self.assertEqual(self.words("respawn-pane"), [])
        self.assertEqual(self.session(), before)

    def test_a_dry_run_changes_nothing(self):
        self.begun()
        before, log = self.session(), self.log()
        self.assertEqual(self.restart("ab12", "--dry-run", "--sonnet"), 0)
        self.assertIn("kit restart --dry-run: would", self.io.err.getvalue())
        self.assertIn('"respawn-pane"', self.io.err.getvalue())
        self.assertEqual(json.loads(self.io.out.getvalue())["keys"], ["--sonnet"])
        self.assertEqual(self.words("respawn-pane"), [])
        self.assertEqual((self.session(), self.log()), (before, log))

    def test_tmux_fails(self):
        self.begun()
        self.io.answers["respawn-pane"] = (1, "", "can't find pane: %7")
        self.assertEqual(self.restart("ab12"), 1)
        self.assertIn("kit restart: tmux: can't find pane: %7", self.io.err.getvalue())
        self.assertEqual(self.log()[-1]["error"], "kit restart: tmux: can't find pane: %7")

    def test_the_servers_of_the_start_before_are_removed(self):
        servers = {"docs": {"command": "docs-server"}}
        web = self.begun(user=lambda web: {"version": 2, "projects": {"web": {"folder": web, "mcp_servers": servers}}})
        path = self.io.mcp_file("ab12")
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.restart("ab12"), 0)
        self.assertEqual(config.read_json(path), {"mcpServers": servers})
        self.user({"version": 2, "projects": {"web": {"folder": web}}})
        self.assertEqual(self.restart("ab12"), 0)
        self.assertFalse(os.path.exists(path))
        self.assertNotIn("--mcp-config", self.session()["argv"])
        self.assertIn({"removed": path}, self.log()[-1]["changes"])

    def test_the_command(self):
        self.begun()
        self.assertEqual(cli.main(["restart", "ab12"], self.io), 0)
        self.assertEqual(len(self.words("respawn-pane")), 1)


BUSY = "\u2500" * 40 + "\n\u276f \n" + "\u2500" * 40 + "\n  \u23f5\u23f5 auto mode on \u00b7 esc to interrupt\n"
ASKS = ("\u2500" * 40 + "\n Bash command\n   rm -r build\n Do you want to proceed?\n \u276f 1. Yes\n   2. No\n"
        "\n Esc to cancel\n")
# read on the staging on 2026-12-06 (Claude Code 2.1.337, tmux 3.5a, capture-pane -p -e): the empty prompt has a
# no-break space and a dim hint; a draft is plain; a notice of a new default at the start is a choice under a line
RULED = "\x1b[38;5;244m" + "\u2500" * 40 + "\x1b[39m"
EMPTY = ("\n" + RULED + "\n\x1b[39m\u276f\u00a0\x1b[2mTry \"edit <filepath> to\u2026\"\x1b[0m\n" + RULED
         + "\n  \x1b[38;5;211m\u23f5\u23f5 auto mode on\x1b[39m (shift+tab to cycle)\n")
DRAFT = EMPTY.replace("\x1b[2mTry \"edit <filepath> to\u2026\"\x1b[0m", "a draft")
# a session of the kit (--name) with a conversation: the name in the line above the prompt, no hint in it; a
# shell left running in the background, said under the box
NAMED = ("\u25cf OK\n\u273b Brewed for 1s \u00b7 done 12:50 PM\n" + "\u2500" * 40 + " kit-test-dhxz-dev \u2500\n"
         "\x1b[39m\u276f\u00a0\n" + RULED + "\n  \u23f5\u23f5 auto mode on (shift+tab to cycle)\n")
SHELL = NAMED.replace("(shift+tab to cycle)", "\u00b7 1 shell \u00b7 \u2193 to manage")
NOTICE = ("\u2500" * 41 + "\n  Autocompact now defaults to 400k tokens\n\n  Auto will now compact near 400k tokens instead "
          "of 1M.\n\n  \u276f Apply (all models)\n    Apply (Opus 5.5 only)\n    Keep 1M\n\n  Enter to confirm \u00b7 "
          "Esc to close\n")


class TheScreen(unittest.TestCase):
    """what a pane of Claude Code shows, read as the start's watch and kit restart --all read it"""

    def test_each_screen(self):
        self.assertEqual(start.shows(IDLE), "idle")
        self.assertEqual(start.shows(BUSY), "busy")
        self.assertEqual(start.shows(ASKS), "choice")          # a question of a tool is no idle prompt
        self.assertEqual(start.shows("\u276f "), "busy")        # the mark alone, with no box
        self.assertEqual(start.shows(IDLE + "Do you trust the files in this folder?"), "trust")
        self.assertEqual(start.shows(""), "busy")
        self.assertEqual(start.shows(NOTICE), "choice")
        # a numbered choice in a box, and a prompt box not closed (a draft of two lines), are no idle prompt
        self.assertEqual(start.shows(IDLE.replace("\u276f \n", "\u276f 1. Yes\n")), "busy")
        self.assertEqual(start.shows(IDLE.replace("\u276f \n", "\u276f fix\n  the tests\n")), "busy")
        # the words of a choice in the conversation, above the prompt's box, are none
        self.assertEqual(start.shows("Esc to cancel, it said\n" + IDLE), "idle")
        self.assertEqual(start.shows(start.ESCAPE.sub("", NAMED)), "idle")
        self.assertEqual(start.shows(start.ESCAPE.sub("", SHELL)), "busy")
        self.assertEqual(start.shows(IDLE.replace("? for shortcuts", "\u26a0 Usage limit reached \u00b7 Continuing "
                                                  "automatically at 1pm \u00b7 Esc to cancel")), "choice")
        plain = start.ESCAPE.sub("", EMPTY)
        self.assertEqual((start.shows(plain), start.shows(start.ESCAPE.sub("", DRAFT))), ("idle", "idle"))

    def test_what_is_typed(self):
        lines = EMPTY.splitlines()
        self.assertFalse(start.typed(lines[2]))                   # the dim hint
        self.assertTrue(start.typed(DRAFT.splitlines()[2]))
        self.assertFalse(start.typed("\u276f "))
        self.assertTrue(start.typed("\u276f \x1b[2mTry\x1b[22m and more"))     # typed after a hint
        self.assertTrue(start.typed("\x1b[2m\u276f\x1b[0m\u00a0x"))
        # a draft in a colour: the 2 and the 0 of a colour's arguments are no dim and no reset
        self.assertTrue(start.typed("\u276f \x1b[38;2;200;100;50mdraft"))
        self.assertTrue(start.typed("\u276f \x1b[38;5;2mdraft"))
        self.assertTrue(start.typed("\u276f \x1b[2m\x1b[38;2;0;22;0mhint\x1b[22m\x1b[38:2::1:2:3m/draft"))
        self.assertFalse(start.typed("\u276f \x1b[2;38;5;2mTry\x1b[0m"))
        self.assertFalse(start.typed("\u276f\u00a0\x1b[2m\x1b[7mT\x1b[27mry\x1b[0m"))   # a cursor on the hint
        self.assertTrue(start.typed("\u276f \x1b[2m\x1b[38;5mTry"))           # a colour cut short: not understood


class TheRestartOfAll(Home):
    """kit restart --all: each running session started anew when it is idle (kit-update, decision 5)"""

    def setUp(self):
        Home.setUp(self)
        for name in ("web", "api"):
            self.folder(name)
            self.assertEqual(self.start(name), 0)
        self.io.listed = "ab12 web\ncd34 api\n"
        self.screens = {"ab12": [IDLE], "cd34": [IDLE]}      # each read of a pane takes the first; the last stays
        self.panes = {"ab12": "%7", "cd34": "%8"}
        self.pids = {}                                         # a pane's process, when tmux tells it
        tmux_of = self.io.tmux

        def fake(args, cwd=None):
            if args[0] == "list-panes":
                sid = args[3][1:]
                self.io.calls.append(("tmux", list(args), cwd))
                if sid not in self.panes:
                    return 1, "", "can't find session"
                return 0, "%s %s -I %s run %s\n" % (self.panes[sid], self.io.python, self.io.main, sid), ""
            if args[0] == "capture-pane" and args[-1].startswith("%"):
                self.io.calls.append(("tmux", list(args), cwd))
                sid = {v: k for k, v in self.panes.items()}[args[-1]]
                seen = self.screens[sid]
                return 0, (seen.pop(0) if len(seen) > 1 else seen[0]), ""
            if args[0] == "display-message" and args[3] in self.pids:
                return 0, "%d\n" % self.pids[args[3]], ""
            return tmux_of(args, cwd)
        self.io.tmux = fake
        self.io.calls, self.io.out, self.io.err = [], textio.StringIO(), textio.StringIO()

    def respawned(self):
        return [c[1][-1] for c in self.calls("tmux") if c[1][0] == "respawn-pane"]

    def test_both_idle(self):
        self.assertEqual(start.restart(self.io, ["--all"]), 0)
        self.assertEqual(self.respawned(), ["ab12", "cd34"])
        self.assertIn("2 session(s), each started anew when it is idle, waited for up to 10 minutes",
                      self.io.out.getvalue())
        self.assertNotIn(("pause", start.ALL_PAUSE), self.io.calls)

    def test_a_busy_one_is_waited_for_then_named(self):
        self.screens["cd34"] = [BUSY]
        self.assertEqual(start.restart_all(self.io, rounds=3), 1)
        self.assertEqual(self.respawned(), ["ab12"])
        self.assertEqual(self.io.calls.count(("pause", start.ALL_PAUSE)), 2)
        self.assertIn("kit restart: cd34 was not idle all the time (at work, at a question, or a message typed and "
                      "not sent); start it anew when it is idle: kit restart cd34\n", self.io.err.getvalue())

    def test_one_that_ends_its_work_is_taken_in_a_later_round(self):
        self.screens["cd34"] = [BUSY, BUSY, IDLE]
        self.assertEqual(start.restart_all(self.io, rounds=3), 0)
        self.assertEqual(self.respawned(), ["ab12", "cd34"])

    def test_a_person_typing_is_not_idle(self):
        typed = IDLE.replace("\u276f \n", "\u276f fix th\n")
        self.screens["cd34"] = [IDLE, typed, typed.replace("fix th", "fix the tests"), IDLE, IDLE]
        self.assertEqual(start.restart_all(self.io, rounds=1), 1)
        self.assertEqual(self.respawned(), ["ab12"])
        self.assertEqual(start.restart_all(self.io, rounds=2), 0)

    def test_a_session_of_the_kit_and_one_with_a_shell_in_the_background(self):
        self.screens["ab12"], self.screens["cd34"] = [NAMED], [SHELL]
        self.assertEqual(start.restart_all(self.io, rounds=2), 1)
        self.assertEqual(self.respawned(), ["ab12"])
        self.assertIn("kit restart cd34", self.io.err.getvalue())

    def test_a_draft_is_not_lost(self):
        self.screens["ab12"], self.screens["cd34"] = [EMPTY], [DRAFT]
        self.assertEqual(start.restart_all(self.io, rounds=2), 1)
        self.assertEqual(self.respawned(), ["ab12"])
        self.assertIn("kit restart cd34", self.io.err.getvalue())

    def process(self, pid, **fields):
        self.put(os.path.join(self.home, ".claude", "sessions", "%d.json" % pid), json.dumps(dict(pid=pid, **fields)))

    def test_claude_codes_own_word_on_its_process(self):
        """the screen is idle and Claude Code's file of the process says it is not: a shell in the background"""
        self.pids = {"%7": 4207, "%8": 4208}
        self.process(4207, status="idle")
        self.process(4208, status="shell")
        self.assertEqual(start.restart_all(self.io, rounds=2), 1)
        self.assertEqual(self.respawned(), ["ab12"])
        self.assertIn("kit restart cd34", self.io.err.getvalue())
        for status in ("busy", "waiting", "starting"):           # a word not known is not idle either
            self.process(4208, status=status)
            self.io.calls = []
            self.assertEqual(start.restart_all(self.io, rounds=1), 1)
            self.assertEqual(self.respawned(), ["ab12"])
        for doc in ({"status": "idle"}, {}, {"status": None}, {"status": 3}):    # no word: the screen alone
            self.process(4208, **doc)
            self.io.calls = []
            self.assertEqual(start.restart_all(self.io, rounds=1), 0)
            self.assertEqual(self.respawned(), ["ab12", "cd34"])
        del self.pids["%8"]                                     # tmux does not tell the process: the screen alone
        self.process(4208, status="shell")
        self.io.calls = []
        self.assertEqual(start.restart_all(self.io, rounds=1), 0)
        self.assertEqual(self.respawned(), ["ab12", "cd34"])

    def test_claude_code_at_work_between_the_two_reads(self):
        self.pids = {"%8": 4208}
        self.process(4208, status="idle")
        read = self.io.pause

        def pause(seconds):
            read(seconds)
            if seconds == start.IDLE_PAUSE:
                self.process(4208, status="busy")
        self.io.pause = pause
        self.assertEqual(start.restart_all(self.io, rounds=1), 1)
        self.assertNotIn("cd34", self.respawned())

    def test_one_that_is_busy_again_at_its_respawn_is_left_for_a_later_round(self):
        # two reads idle, then the read right before the respawn: busy; then idle again
        self.screens["cd34"] = [IDLE, IDLE, BUSY, IDLE]
        self.assertEqual(start.restart_all(self.io, rounds=1), 1)
        self.assertEqual(self.respawned(), ["ab12"])
        self.assertIn("kit restart cd34", self.io.err.getvalue())
        self.assertEqual(start.restart_all(self.io, rounds=1), 0)
        self.assertEqual(self.respawned(), ["ab12", "ab12", "cd34"])

    def test_one_that_is_not_started_anew_is_named(self):
        self.io.prepare_rc, self.io.lacking = 1, ["tmux"]
        self.assertEqual(start.restart_all(self.io, rounds=1), 1)
        self.assertEqual(self.respawned(), [])
        self.assertIn("kit restart: ab12 was not started anew (the message above says why)\n", self.io.err.getvalue())

    def test_the_session_this_runs_in_is_left_and_named(self):
        self.io.environ[plan.SESSION_VAR] = "ab12"
        self.assertEqual(start.restart(self.io, ["--all"]), 1)
        self.assertEqual(self.respawned(), ["cd34"])
        self.assertIn("kit restart: ab12 is the session this runs in; start it anew after this: kit restart ab12\n",
                      self.io.err.getvalue())

    def test_a_session_stopped_meanwhile_is_left_out(self):
        del self.panes["cd34"]
        self.io.listed = "ab12 web\n"
        self.assertEqual(start.restart(self.io, ["--all"]), 0)
        self.assertEqual(self.respawned(), ["ab12"])

    def test_a_pane_closed_by_hand_is_named_by_the_restart(self):
        del self.panes["cd34"]
        self.assertEqual(start.restart(self.io, ["--all"]), 1)
        self.assertEqual(self.respawned(), ["ab12"])
        self.assertIn("cd34", self.io.err.getvalue())

    def test_no_session(self):
        self.io.listed = ""
        self.assertEqual(start.restart(self.io, ["--all"]), 0)
        self.assertEqual(self.io.out.getvalue(), "kit restart: no session of the kit is running\n")

    def test_no_other_key(self):
        self.assertEqual(start.restart(self.io, ["--all", "--opus"]), 2)
        self.assertEqual(self.respawned(), [])


# the pattern the centre takes a running session of kit list by, each line stripped (centre/agents.py, ROW_RE, of
# the change control-panel)
CENTRE_ROW = re.compile(r"([a-z0-9]{4})\s+(\S+)")


class ThePast(Home):
    """past-sessions: an ended session kept (kit kill, the sweep of kit list), listed apart, brought back by kit
    restart ID, and chosen by kit start with no project"""

    def begun(self, sid="ab12", keys=(), said="fix the login page", cid=None, project="web"):
        """the session SID of PROJECT started with KEYS, the hook's file naming its conversation, which is among the
        folder's conversations with the first message SAID; its conversation's ID"""
        self.io.ids = [sid]
        self.web = self.folder(project)
        self.assertEqual(self.start(project, *keys), 0)
        cid = cid or "5ecec735-0000-4000-8000-%012d" % (len(self.io.calls) + len(os.listdir(self.io.sessions)))
        self.put(self.io.conversation_file(sid), cid + "\n")
        self.chat(cid, said)
        self.io.calls, self.io.out, self.io.err = [], textio.StringIO(), textio.StringIO()
        return cid

    def chat(self, cid, said="fix the login page"):
        """the conversation's file as Claude Code 2.1.337 writes it: lines of its own before the first message"""
        lines = [{"type": "custom-title", "customTitle": "web-ab12", "sessionId": cid},
                 {"type": "user", "isMeta": True, "message": {"role": "user", "content": "<local-command-caveat>x"}},
                 {"type": "user", "message": {"role": "user", "content": "<command-name>/model</command-name>"}},
                 {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]}},
                 {"type": "user", "message": {"role": "user", "content": said}}]
        return self.put(os.path.join(self.io.chats(self.web), cid + ".jsonl"),
                        "not json\n" + "".join(json.dumps(line) + "\n" for line in lines))

    def killed(self, sid="ab12"):
        self.io.listed = "%s web\n" % sid
        self.assertEqual(tmux.kill(self.io, [sid]), 0)
        self.io.listed = ""
        self.io.calls, self.io.out, self.io.err = [], textio.StringIO(), textio.StringIO()

    def ended(self, *keys, said="fix the login page"):
        """the session ab12 of web started with KEYS and stopped by kit kill: its conversation's ID"""
        cid = self.begun(keys=keys, said=said)
        self.killed()
        return cid

    def words(self, word):
        return [c[1] for c in self.calls("tmux") if c[1][0] == word]

    # a session that ended is kept

    def test_a_session_stopped_by_kit_kill_is_kept(self):
        cid = self.begun(keys=("--opus", "--agent", "qa"))
        self.io.listed = "ab12 web\n"
        self.assertEqual(tmux.kill(self.io, ["ab12"]), 0)
        self.assertEqual(self.io.out.getvalue(),
                         "stopped ab12; bring it back with its conversation: kit restart ab12\n")
        r = past.read(self.io, "ab12")
        self.assertEqual((r["project"], r["folder"], r["agent"], r["keys"], r["conversation"], r["words"]),
                         ("web", self.web, "qa", ["--opus", "--agent", "qa"], cid, "fix the login page"))
        self.assertEqual(os.stat(self.io.past_file("ab12")).st_mode & 0o777, 0o600)   # its first words are the user's
        self.assertEqual(r["ended"], self.log()[-1]["time"])
        self.assertFalse({"env", "argv", "unset", "mcp"} & set(config.read_json(self.io.past_file("ab12"))))
        self.assertEqual(stat.S_IMODE(os.stat(self.io.past_file("ab12")).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(self.io.sessions)), [])
        record = self.log()[-1]
        self.assertEqual((record["command"], record["id"]), ("kill", "ab12"))
        self.assertIn({"write": self.io.past_file("ab12"), "content": "ended session", "conversation": cid},
                      record["changes"])
        self.assertIn({"removed": self.io.conversation_file("ab12")}, record["changes"])

    def test_the_process_of_the_pane_says_the_conversation_first(self):
        """the hook's file may be of another Claude Code with the session's variables: the process of the pane wins"""
        self.begun()
        cid = "5ecec735-0000-4000-8000-00000000beef"
        self.chat(cid, "the other one")
        self.io.answers["list-panes"] = (0, "%%7 %s -I %s run ab12\n" % (self.io.python, self.io.main), "")
        self.io.answers["display-message"] = (0, "4242\n", "")
        self.put(os.path.join(self.home, ".claude", "sessions", "4242.json"),
                 json.dumps({"pid": 4242, "sessionId": cid, "cwd": self.web, "tmux": "ab12:@0.%7"}))
        self.killed()
        self.assertEqual((past.read(self.io, "ab12")["conversation"], past.read(self.io, "ab12")["words"]),
                         (cid, "the other one"))

    def test_a_session_that_ended_by_itself_is_kept(self):
        cid = self.begun()
        old = time.time() - 3600
        os.utime(self.io.session_file("ab12"), (old, old))
        os.utime(self.chat(cid, "fix it"), (old + 60, old + 60))
        self.assertEqual(tmux.list_sessions(self.io, []), 0)       # tmux has no server: the session is gone
        r = past.read(self.io, "ab12")
        self.assertEqual((r["conversation"], r["ended"], r["words"]), (cid, past.iso(old + 60), "fix it"))
        self.assertEqual(sorted(os.listdir(self.io.sessions)), [])
        (record,) = self.log()[-1:]
        self.assertEqual((record["command"], record["gone"]), ("list", True))
        self.assertIn({"removed": self.io.conversation_file("ab12")}, record["changes"])
        self.assertIn("ended, the newest first:\n", self.io.out.getvalue())

    def test_a_young_or_running_session_is_left(self):
        self.begun()
        self.assertEqual(tmux.list_sessions(self.io, []), 0)       # its config is younger than two minutes
        self.assertEqual((past.records(self.io), sorted(os.listdir(self.io.sessions))),
                         ([], ["ab12.conversation", "ab12.json"]))

    def test_the_hook_s_file_of_a_session_gone_long_ago_is_removed(self):
        self.put(self.io.conversation_file("zz11"), "5ecec735-0000-4000-8000-000000000001\n")
        old = time.time() - 3600
        os.utime(self.io.conversation_file("zz11"), (old, old))
        tmux.sweep(self.io)
        self.assertFalse(os.path.exists(self.io.conversation_file("zz11")))

    def test_no_record_when_the_conversation_is_not_known(self):
        self.begun()
        os.unlink(self.io.conversation_file("ab12"))
        self.io.listed = "ab12 web\n"
        self.assertEqual(tmux.kill(self.io, ["ab12"]), 0)
        self.assertEqual((self.io.out.getvalue(), past.records(self.io)), ("stopped ab12\n", []))

    def flags(self, sid):
        argv = self.session(sid)["argv"]
        return ("--resume", plan_flag(argv, "--resume")) if "--resume" in argv else ("--continue" in argv)

    def test_each_agent_of_a_folder_goes_on_with_its_own_conversation(self):
        first = self.begun()                                   # the project's own agent
        self.killed()
        self.io.ids = ["cd34", "ef56", "gh78"]
        self.assertEqual(self.start("web", "--agent", "qa"), 0)
        self.assertIs(self.flags("cd34"), False)               # the folder's last one is another agent's: a new one
        second = "5ecec735-0000-4000-8000-00000000beef"
        self.put(self.io.conversation_file("cd34"), second + "\n")
        self.chat(second)
        self.killed("cd34")
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.flags("ef56"), ("--resume", first))
        self.killed("ef56")
        self.assertEqual(self.start("web", "--agent", "qa"), 0)
        self.assertEqual(self.flags("gh78"), ("--resume", second))

    def test_a_conversation_a_running_session_is_in_is_not_joined(self):
        self.begun()
        self.io.listed = "ab12 web\n"                          # it runs
        self.io.ids = ["cd34"]
        self.assertEqual(self.start("web"), 0)
        self.assertIs(self.flags("cd34"), False)

    def test_tmux_not_read_and_the_conversation_is_taken_for_one_in_use(self):
        self.begun()
        real = self.io.tmux
        self.io.tmux = lambda args, cwd=None: (1, "", "permission denied") if args[0] == "list-sessions" \
            else real(args, cwd)
        self.io.ids = ["cd34"]
        self.assertEqual(self.start("web"), 0)
        self.assertIs(self.flags("cd34"), False)

    def test_a_session_that_ended_unseen_gives_its_conversation_back(self):
        cid = self.begun()                                     # its file is there, tmux lists nothing: the machine
        self.io.ids = ["cd34"]                                 # was started again
        self.assertEqual(self.start("web"), 0)
        self.assertEqual(self.flags("cd34"), ("--resume", cid))

    def test_no_record_when_the_conversation_is_not_on_the_machine(self):
        cid = self.begun()
        os.unlink(os.path.join(self.io.chats(self.web), cid + ".jsonl"))
        self.killed()
        self.assertEqual(past.records(self.io), [])

    def kept(self, n, cid, ended):
        """the session sNNN of web, its config written as a start does, kept as ended at ENDED"""
        sid = "s%03d" % n
        config.write(self.io.session_file(sid), {"id": sid, "project": "web", "folder": self.web, "keys": []})
        self.chat(cid)
        return past.keep(self.io, sid, cid, past.iso(ended))

    def test_the_newest_20_one_for_a_conversation(self):
        self.web = self.folder("web")
        base = time.time() - 86400
        for n in range(21):
            self.kept(n, "5ecec735-0000-4000-8000-%012d" % n, base + n)
        self.assertEqual([r["id"] for r in past.records(self.io)], ["s%03d" % n for n in range(20, 0, -1)])
        changes = self.kept(30, "5ecec735-0000-4000-8000-%012d" % 5, base + 30)
        self.assertIn({"removed": self.io.past_file("s005")}, changes)
        self.assertEqual(len(past.records(self.io)), 20)
        self.assertEqual(past.records(self.io)[0]["id"], "s030")

    def test_a_record_older_than_the_newest_20_is_not_written(self):
        """the sweep's record has the time of its conversation's last change, which may be older than the 20 kept"""
        self.web = self.folder("web")
        base = time.time() - 86400
        for n in range(20):
            self.kept(n, "5ecec735-0000-4000-8000-%012d" % n, base + n)
        before = [r["id"] for r in past.records(self.io)]
        changes = self.kept(30, "5ecec735-0000-4000-8000-%012d" % 30, base - 3600)
        self.assertEqual([c.get("not kept") for c in changes], [self.io.past_file("s030")])
        self.assertFalse(os.path.exists(self.io.past_file("s030")))
        self.assertEqual([r["id"] for r in past.records(self.io)], before)
        # nor one older than a record of its own conversation
        changes = self.kept(31, "5ecec735-0000-4000-8000-%012d" % 19, base + 10)
        self.assertEqual([c.get("not kept") for c in changes], [self.io.past_file("s031")])
        self.assertTrue(os.path.exists(self.io.past_file("s019")))

    def test_a_file_that_is_not_json_is_removed_by_kit_list(self):
        """only a regular file past/ID.json that is not JSON at all; a record of a newer kit's form, a link, a folder,
        a file being written and one not read now stay, and none is listed"""
        self.ended()
        for name, text in (("zz99", "{"), ("yy88", '{"id": "yy88", "form": 2}'), ("ww66", "[1]")):
            self.put(self.io.past_file(name), text)
        with open(self.io.past_file("xx77"), "wb") as f:                   # not UTF-8
            f.write(b"\xff\xfe")
        outside = self.put(os.path.join(self.io.home, "elsewhere.json"), "not json")
        os.symlink(outside, self.io.past_file("vv55"))                      # a link: not followed, not removed
        # the folder and the temporary file guard the rule; the code before the fix kept them too, so they do not
        # prove it (the record of another form, the list, the link and the byte order mark do)
        os.mkdir(self.io.past_file("uu44"))                                 # a folder named ID.json
        self.put(os.path.join(self.io.past, ".tt33.json.a1b2c3"), "{")      # the temporary file of a write
        with open(self.io.past_file("ss22"), "wb") as f:                    # JSON after a byte order mark
            f.write(b'\xef\xbb\xbf{"id": "ss22"}')
        self.put(os.path.join(self.io.past, "notes.txt"), "the user's")
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertEqual(sorted(os.listdir(self.io.past)), [".tt33.json.a1b2c3", "ab12.json", "notes.txt", "ss22.json",
                                                            "uu44.json", "vv55.json", "ww66.json", "yy88.json"])
        self.assertTrue(os.path.isfile(outside))
        self.assertEqual([c for c in self.log()[-1]["changes"] if c.get("not JSON")],
                         [{"removed": self.io.past_file("xx77"), "not JSON": True},
                          {"removed": self.io.past_file("zz99"), "not JSON": True}])
        self.assertEqual([r["id"] for r in past.records(self.io)], ["ab12"])
        self.assertEqual(self.io.out.getvalue().count("\n"), 6)              # none running, one ended row: no more

    def test_a_file_not_read_now_or_changed_meanwhile_stays(self):
        self.put(self.io.past_file("zz99"), "{")
        with mock.patch.object(past, "_raw", side_effect=OSError(5, "Input/output error")):
            self.assertEqual(past.prune(self.io), [])
        real = past._raw

        def rewritten(path):                                              # a keep() moved its record in meanwhile
            data = real(path)
            self.put(path + ".new", '{"id": "zz99"}')
            os.replace(path + ".new", path)
            return data
        with mock.patch.object(past, "_raw", side_effect=rewritten):
            self.assertEqual(past.prune(self.io), [])
        self.assertTrue(os.path.isfile(self.io.past_file("zz99")))

    def test_a_long_project_keeps_each_word_of_an_ended_row(self):
        """an ended row shows 24 characters of a project, so its first words show; the cut at 80 columns takes the
        first words only: a row of two words would be a running session to the centre (CENTRE_ROW)"""
        long = "owner/" + "n" * 134
        record = {"id": "ab12", "project": long, "agent": None, "ended": "2026-12-07T10:00:00+00:00",
                  "words": "fix the login page"}
        lines = tmux.table(("ID", "PROJECT", "AGENT", "ENDED", "FIRST WORDS"), tmux.ended_rows([record]))
        self.assertEqual(lines[1].split(), ["ab12", "owner/" + "n" * 17 + "…", "-"] + past.shown_time(record).split()
                         + ["fix", "the", "login", "page"])
        self.assertLessEqual(len(lines[1]), tmux.COLUMNS)
        self.assertIsNone(CENTRE_ROW.fullmatch(lines[1].strip()))
        self.assertEqual(tmux.short("n" * 24), "n" * 24)
        short = tmux.table(("ID", "PROJECT", "AGENT", "ENDED", "FIRST WORDS"),
                           tmux.ended_rows([dict(record, project="web", words="x" * 200)]))
        self.assertEqual(len(short[1]), tmux.COLUMNS)
        self.assertTrue(short[1].endswith("x"))

    def test_kit_restart_of_a_running_project_s_name_is_that_project_s(self):
        """an ended session whose ID is the name of a running project: kit restart NAME restarts the project's"""
        self.begun("docs")
        self.killed("docs")
        self.begun("ab12", project="docs")
        self.io.listed = "ab12 docs\n"
        start.restart(self.io, ["docs"])   # the running path: the fakes give it no pane, so it stops there
        self.assertIn("kit restart: the session ab12 has no pane", self.io.err.getvalue())
        self.assertNotIn("brought back", self.io.out.getvalue())
        self.assertEqual(self.words("new-session"), [])
        self.assertIsNotNone(past.read(self.io, "docs"))

    def test_a_record_whose_conversation_is_gone_is_removed_by_kit_list(self):
        cid = self.ended()
        os.unlink(os.path.join(self.io.chats(self.web), cid + ".jsonl"))
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertFalse(os.path.exists(self.io.past_file("ab12")))
        self.assertEqual(self.io.out.getvalue(), "no session is running; start one: kit start PROJECT\n")
        self.assertIn({"removed": self.io.past_file("ab12"), "conversation gone": cid}, self.log()[-1]["changes"])

    def test_a_new_session_never_gets_the_id_of_a_record(self):
        self.ended()
        self.io.ids = ["ab12", "cd34"]
        self.assertEqual(self.start("web"), 0)
        self.assertTrue(os.path.exists(self.io.session_file("cd34")))

    def test_the_first_words_are_cut(self):
        self.web = self.folder("web")
        path = self.chat("5ecec735-0000-4000-8000-000000000001", "a  long\nmessage " + "x" * 100)
        self.assertEqual(past.words(path), "a long message " + "x" * 44 + "…")
        self.assertEqual(len(past.words(path)), past.WORDS)
        self.assertEqual(past.words(os.path.join(self.home, "none.jsonl")), "")

    # kit list shows the running and the ended sessions apart

    def test_one_running_and_one_ended(self):
        self.begun("ab12")
        cid = self.begun("cd34", said="write the tests")
        self.killed("cd34")
        self.io.listed = "ab12 web\n"
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        r = past.read(self.io, "cd34")
        self.assertEqual(self.io.out.getvalue(),
                         "ID     PROJECT\nab12   web\nopen one: kit attach ID\n\nended, the newest first:\n"
                         "ID     PROJECT  AGENT  ENDED             FIRST WORDS\n"
                         "cd34   web      -      %s  write the tests\n"
                         "bring one back with its conversation: kit restart ID\n" % past.shown_time(r))
        self.assertEqual(r["conversation"], cid)
        rows = [m.groups() for m in (CENTRE_ROW.fullmatch(line.strip())
                                     for line in self.io.out.getvalue().splitlines()) if m]
        self.assertEqual(rows, [("ab12", "web")])                  # the centre's reading: the running ones only

    def test_for_a_program(self):
        self.begun("ab12")
        self.begun("cd34", keys=("--agent", "qa"))
        self.killed("cd34")
        self.io.listed = "ab12 web\n"
        self.assertEqual(tmux.list_sessions(self.io, ["--json"]), 0)
        r = past.read(self.io, "cd34")
        self.assertEqual(json.loads(self.io.out.getvalue()),
                         {"running": [{"id": "ab12", "project": "web", "agent": None}],
                          "ended": [{"id": "cd34", "project": "web", "agent": "qa", "ended": r["ended"],
                                     "words": "fix the login page"}]})
        self.assertEqual(tmux.list_sessions(self.io, ["--all"]), 2)

    def test_an_ended_session_whose_conversation_goes_on_is_not_listed(self):
        cid = self.ended()
        self.begun("cd34", cid=cid)                                # kit start web took the folder's last
        self.io.listed = "cd34 web\n"
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertNotIn("ended", self.io.out.getvalue())
        self.assertTrue(os.path.exists(self.io.past_file("ab12")))

    def test_a_long_row_is_cut_at_80_columns(self):
        self.begun(project="a-project-with-a-name-of-many-words", said="w" * 59)
        self.killed()
        tmux.list_sessions(self.io, [])
        lines = self.io.out.getvalue().splitlines()
        self.assertTrue(lines[-2].startswith("ab12 "))
        self.assertEqual(max(len(line) for line in lines), 80)

    # kit restart brings an ended session back

    def test_brought_back(self):
        cid = self.ended("--opus", "--new")
        self.assertEqual(start.restart(self.io, ["ab12"]), 0)
        self.assertEqual(self.io.out.getvalue(), "brought back ab12; open it: kit attach ab12\n")
        (new,) = self.words("new-session")
        self.assertEqual((new[:4], new[-1]), (["new-session", "-d", "-s", "ab12"], "web"))
        self.assertEqual(self.words("respawn-pane"), [])
        argv = self.session()["argv"]
        self.assertEqual((plan_flag(argv, "--resume"), plan_flag(argv, "--model"), "--continue" in argv),
                         (cid, "opus", False))
        self.assertEqual(self.session()["keys"], ["--opus"])
        self.assertIsNone(past.read(self.io, "ab12"))
        self.assertEqual(past.current(self.io, "ab12"), cid)
        record = self.log()[-1]
        self.assertEqual((record["command"], record["id"]), ("restart", "ab12"))
        self.assertIn({"removed": self.io.past_file("ab12")}, record["changes"])
        self.io.listed = "ab12 web\n"
        self.io.out = textio.StringIO()
        tmux.list_sessions(self.io, [])
        self.assertEqual(self.io.out.getvalue(), "ID     PROJECT\nab12   web\nopen one: kit attach ID\n")

    def test_a_record_with_a_byte_order_mark_is_listed_and_brought_back(self):
        """an editor's byte order mark: the sweep keeps the record (_cut), so it is read as well, not a dead file"""
        cid = self.ended()
        with open(self.io.past_file("ab12"), "rb") as f:
            data = f.read()
        with open(self.io.past_file("ab12"), "wb") as f:
            f.write(b"\xef\xbb\xbf" + data)
        tmux.list_sessions(self.io, [])
        self.assertIn("ab12", self.io.out.getvalue().split("ended, the newest first:")[1])
        self.assertEqual([r["id"] for r in past.records(self.io)], ["ab12"])
        self.assertEqual(start.restart(self.io, ["ab12"]), 0)
        self.assertEqual(plan_flag(self.session()["argv"], "--resume"), cid)
        self.assertFalse(os.path.exists(self.io.past_file("ab12")))

    def test_a_link_in_place_of_a_record_is_not_read(self):
        """the design: a link is neither listed nor counted, and the sweep leaves it"""
        self.ended()
        kept = os.path.join(self.io.home, "kept.json")
        os.rename(self.io.past_file("ab12"), kept)
        os.symlink(kept, self.io.past_file("ab12"))
        tmux.list_sessions(self.io, [])
        self.assertNotIn("ended", self.io.out.getvalue())
        self.assertEqual((past.records(self.io), past.read(self.io, "ab12")), ([], None))
        self.assertTrue(os.path.islink(self.io.past_file("ab12")))

    def test_a_fifo_in_place_of_a_record_does_not_stop_kit_list(self):
        self.ended()
        os.unlink(self.io.past_file("ab12"))
        os.mkfifo(self.io.past_file("ab12"))
        done = []
        t = threading.Thread(target=lambda: done.append(tmux.list_sessions(self.io, [])), daemon=True)
        t.start()
        t.join(5)
        if not done:   # the FIFO opened for writing lets a list that waits on it go on, so the test ends
            try:
                os.close(os.open(self.io.past_file("ab12"), os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                pass
            t.join(5)
        self.assertEqual(done, [0])
        self.assertNotIn("ended", self.io.out.getvalue())
        self.assertIsNone(past.read(self.io, "ab12"))
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.io.past_file("ab12")).st_mode))

    def test_keys_after_the_keys_of_its_start(self):
        self.ended("--opus")
        self.assertEqual(start.restart(self.io, ["ab12", "--sonnet"]), 0)
        self.assertEqual(plan_flag(self.session()["argv"], "--model"), "sonnet")
        self.assertEqual(self.session()["keys"], ["--opus", "--sonnet"])

    def refused(self, rc, *words, args=("ab12",)):
        """kit restart refused with RC, its message naming each of WORDS; nothing started, the record kept"""
        self.assertEqual(start.restart(self.io, list(args)), rc)
        for w in words:
            self.assertIn(w, self.io.err.getvalue())
        self.assertEqual(self.words("new-session"), [])
        self.assertFalse(os.path.exists(self.io.session_file("ab12")))
        self.assertIsNotNone(past.read(self.io, "ab12"))

    def test_the_conversation_is_gone(self):
        cid = self.ended()
        os.unlink(os.path.join(self.io.chats(self.web), cid + ".jsonl"))
        self.refused(1, "no longer on the machine", "kit start web")

    def test_the_conversation_goes_on_elsewhere(self):
        cid = self.ended()
        self.begun("cd34", cid=cid)
        self.io.listed = "cd34 web\n"
        self.refused(1, "goes on in the session cd34", "kit attach cd34")

    def test_the_folder_moved(self):
        self.ended()
        other = self.folder("elsewhere")
        self.user({"version": 2, "projects": {"web": {"folder": other}}})
        self.refused(2, "kit restart: ab12 worked in %s" % self.web, "now in %s" % other)

    def test_the_folder_is_gone(self):
        self.ended()
        shutil.rmtree(self.web)
        self.refused(2, "kit restart: ")

    def test_a_tmux_session_of_that_name_that_is_not_the_kit_s(self):
        self.ended()
        self.io.running = {"ab12"}
        self.refused(1, "not the kit's")

    def test_a_new_conversation(self):
        cid = self.ended()
        os.unlink(os.path.join(self.io.chats(self.web), cid + ".jsonl"))
        self.assertEqual(start.restart(self.io, ["ab12", "--new"]), 0)
        argv = self.session()["argv"]
        self.assertEqual(("--resume" in argv, "--continue" in argv), (False, False))
        self.assertIsNone(past.read(self.io, "ab12"))

    def test_the_dry_run(self):
        self.ended()
        self.assertEqual(start.restart(self.io, ["ab12", "--dry-run"]), 0)
        self.assertIn('would {"remove": "%s"}' % self.io.past_file("ab12"), self.io.err.getvalue())
        self.assertEqual(self.words("new-session"), [])
        self.assertEqual((os.path.exists(self.io.session_file("ab12")), os.path.exists(self.io.past_file("ab12"))),
                         (False, True))

    # kit start with no project offers the sessions started before

    def both(self):
        """X = ab12 running, Y = cd34 ended; the conversation of Y"""
        self.begun("ab12")
        cid = self.begun("cd34", said="write the tests")
        self.killed("cd34")
        self.io.listed = "ab12 web\n"
        return cid

    def test_no_terminal(self):
        self.both()
        self.assertEqual(start.start(self.io, []), 2)
        out = self.io.out.getvalue().splitlines()
        self.assertEqual(out[0].split(), ["ID", "PROJECT", "AGENT", "STATE", "FIRST", "WORDS"])
        self.assertEqual(out[1].split(), ["ab12", "web", "-", "running"])
        self.assertEqual(out[2].split()[:5], ["cd34", "web", "-", "ended", past.shown_time(past.read(self.io, "cd34"))[:10]])
        self.assertIn("kit start PROJECT", self.io.err.getvalue())
        self.assertEqual(self.words("new-session") + self.calls("exec"), [])

    def test_a_choice_on_a_terminal(self):
        cid = self.both()
        self.io.terminal, self.io.inp = True, textio.StringIO("2\n")
        with self.assertRaises(Replaced):
            start.start(self.io, [])
        self.assertTrue(self.io.out.getvalue().startswith("the sessions started before:\n#  ID"))
        self.assertIn("\n2  cd34 ", self.io.out.getvalue())
        (new,) = self.words("new-session")
        self.assertEqual(new[:4], ["new-session", "-d", "-s", "cd34"])
        self.assertEqual(plan_flag(self.session("cd34")["argv"], "--resume"), cid)
        self.assertEqual(self.calls("exec")[0][1], ["tmux", "attach-session", "-t", "=cd34"])

    def test_a_running_one_chosen(self):
        self.both()
        self.io.terminal, self.io.inp = True, textio.StringIO("1\n")
        with self.assertRaises(Replaced):
            start.start(self.io, [])
        self.assertEqual(self.words("new-session"), [])
        self.assertEqual(self.calls("exec")[0][1], ["tmux", "attach-session", "-t", "=ab12"])

    def test_no_choice(self):
        """Enter, q and the end of the input (Ctrl-D): nothing, exit 0; Ctrl-C: nothing, exit 130; a number not of
        the list and a word: exit 2, said"""
        self.both()

        class Interrupted:
            def readline(self):
                raise KeyboardInterrupt

        for answer, rc in (("\n", 0), ("q\n", 0), ("", 0), (Interrupted(), 130), ("9\n", 2), ("x\n", 2)):
            self.io.out, self.io.err = textio.StringIO(), textio.StringIO()
            self.io.terminal = True
            self.io.inp = answer if not isinstance(answer, str) else textio.StringIO(answer)
            self.assertEqual(start.start(self.io, []), rc, answer)
            self.assertTrue(self.io.out.getvalue().startswith("the sessions started before:"), answer)
            self.assertEqual(self.io.out.getvalue().endswith("> \n"), answer in ("", ) or rc == 130, answer)
            self.assertEqual(self.io.err.getvalue(), {"9\n": "kit start: 9 is no number of the list\n",
                                                      "x\n": "kit start: x is no number of the list\n"}.get(answer, ""))
        self.assertEqual(self.words("new-session") + self.calls("exec"), [])
        self.assertTrue(os.path.exists(self.io.past_file("cd34")))

    def test_nothing_started_before(self):
        self.io.terminal = True
        self.assertEqual(start.start(self.io, []), 2)
        self.assertEqual(self.io.out.getvalue(), "")
        self.assertIn("the project's name is missing", self.io.err.getvalue())


@unittest.skipUnless(shutil.which("tmux"), "no tmux")
class TheRealTmux(unittest.TestCase):
    """the words of tmux on a server of the test's own (TMUX_TMPDIR is the test's folder, no TMUX): a session of the
    kit is started, marked, listed and stopped; the user's tmux is not reached"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = os.path.realpath(t.name)
        # the server's socket is TMUX_TMPDIR/tmux-UID/default, and the path of a socket has 107 bytes at most
        socket = os.path.join(self.home, "tmux-%d" % os.getuid(), "default")
        if len(socket.encode()) > 107:
            self.skipTest("the test's folder is too long for the socket of tmux: %s" % socket)
        self.io = Io({"HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TMUX_TMPDIR": self.home},
                     self.home)
        self.io.out, self.io.err = textio.StringIO(), textio.StringIO()
        self.addCleanup(self.io.tmux, ["kill-server"])

    def test_a_session_of_the_kit(self):
        config.write(self.io.session_file("ab12"), {"id": "ab12", "project": "web", "folder": self.home,
                                                    "env": {}, "unset": [], "argv": ["sleep", "30"]})
        rc, _, err = self.io.tmux(tmux.new_session("ab12", "web", self.io.python, self.io.main), cwd=self.home)
        self.assertEqual((rc, err), (0, ""))
        self.io.tmux(["new-session", "-d", "-s", "main", "sleep", "30"])
        self.assertEqual(tmux.sessions(self.io), [("ab12", "web")])
        self.assertTrue(self.io.has_session("ab12"))
        self.assertEqual(tmux.kill(self.io, ["ab12"]), 0)
        self.assertEqual(tmux.sessions(self.io), [])
        self.assertTrue(self.io.has_session("main"))

    def pids(self, sid):
        return self.io.tmux(["list-panes", "-s", "-t", "=" + sid, "-F", "#{pane_id} #{pane_pid}"])[1].split()

    def test_a_session_started_anew_keeps_its_tmux_session(self):
        config.write(self.io.session_file("ab12"), {"id": "ab12", "project": "web", "folder": self.home,
                                                    "env": {}, "unset": [], "argv": ["sleep", "30"]})
        self.io.tmux(tmux.new_session("ab12", "web", self.io.python, self.io.main), cwd=self.home)
        self.io.tmux(["split-window", "-d", "-t", "=ab12:", "sleep", "30"])     # a pane the person opened
        self.io.tmux(["new-session", "-d", "-s", "main", "sleep", "30"])
        self.assertIsNone(tmux.pane(self.io, "main"))
        at = tmux.pane(self.io, "ab12")
        before = self.pids("ab12")
        self.assertEqual((at, len(before)), (before[0], 4))
        rc, _, err = self.io.tmux(tmux.respawn(at, "ab12", self.io.python, self.io.main))
        self.assertEqual((rc, err), (0, ""))
        after = self.pids("ab12")
        self.assertEqual((after[0], after[2:]), (at, before[2:]))       # the same pane; the person's is untouched
        self.assertNotEqual(after[1], before[1])                        # a new process in it
        self.assertEqual(tmux.sessions(self.io), [("ab12", "web")])     # the name and the mark stay
        self.assertEqual(tmux.pane(self.io, "ab12"), at)                # and it can be started anew once more

    def test_a_session_started_anew_from_inside_itself(self):
        """the command run by the session's own process, as an agent runs kit restart of its session: tmux stops that
        process and starts the new one in one request, so the one that asked need not live to see it"""
        mark = os.path.join(self.home, "asked")
        script = ('test -e "$1" && { : > "$1.again"; exec sleep 30; }; : > "$1"; '
                  'tmux respawn-pane -k -t "$TMUX_PANE" "$2" -I "$3" run ab12; sleep 30')
        config.write(self.io.session_file("ab12"), {
            "id": "ab12", "project": "web", "folder": self.home, "env": {}, "unset": [],
            "argv": ["sh", "-c", script, "sh", mark, self.io.python, self.io.main]})
        self.io.tmux(tmux.new_session("ab12", "web", self.io.python, self.io.main), cwd=self.home)
        at = tmux.pane(self.io, "ab12")
        for _ in range(100):
            if os.path.exists(mark + ".again"):
                break
            self.io.pause(0.1)
        self.assertTrue(os.path.exists(mark + ".again"), "the second process did not start")
        self.assertEqual((tmux.sessions(self.io), tmux.pane(self.io, "ab12")), ([("ab12", "web")], at))


if __name__ == "__main__":
    unittest.main()
