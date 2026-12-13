"""test_config.py - kit/config.py: the defaults, the user's file over them, the checks, the copy and the write, the old
files. Each test works in a folder of its own; no file of the machine is read or written.
    python3 -m unittest discover -s tests"""
import hashlib, json, os, stat, tempfile, unittest

from kit import config, old, quoted
from kit.config import ConfigError


class Folder(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.dir = self._t.name
        self.path = os.path.join(self.dir, "agent-kit", "config.json")

    def tearDown(self):
        self._t.cleanup()

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def user(self, doc):
        return self.put(self.path, json.dumps(doc))

    def fields(self, doc, name="web"):
        user, kit = config.read(self.user(doc))
        return config.session(kit, user, name)


class TheDefaults(unittest.TestCase):
    def test_the_defaults_have_each_field_and_no_other(self):
        kit = config.defaults()
        self.assertEqual(set(kit), {"version", "user", "session", "agents", "projects"})
        self.assertEqual(set(kit["session"]), set(config.SESSION))
        self.assertEqual(set(kit["user"]), set(config.USER))
        self.assertEqual((kit["agents"], kit["projects"]), ({}, {}))

    def test_the_defaults_of_config_md(self):
        """the release's defaults are Claude Code's own: no model, effort, window, agent or prompt of the kit"""
        s = config.defaults()["session"]
        self.assertEqual((s["model"], s["effort"], s["subagent_model"], s["subagent_effort"]), (None,) * 4)
        self.assertEqual(s["compact_window"], None)
        self.assertNotIn("context_window", s)
        self.assertEqual((s["advisor"], s["permission_mode"], s["prompt_suggestions"], s["remote_control"]),
                         ("off", "auto", False, True))
        self.assertEqual((s["claude_ai_skills"], s["claude_ai_plugins"], s["claude_ai_connectors"]),
                         (False, False, False))
        self.assertEqual((s["env"], s["plugins"], s["output_style"], s["fallback_model"]), ({}, [], None, None))
        self.assertEqual((s["agent"], s["system_prompt"], s["system_prompt_append"]), (None, None, None))
        self.assertEqual((s["tools"], s["mcp_servers"], s["mcp_strict"]), (None, {}, False))
        self.assertEqual((s["bundled_skills"], s["bundled_skills_off"]), (True, []))
        self.assertEqual((s["name_prefix"], s["name_postfix"]), (None, None))
        self.assertIs(config.defaults()["user"]["claude_ai_connectors"], True)


class TheFirstConfig(Folder):
    def test_no_config_yet(self):
        self.assertTrue(config.first_config(self.path))
        with open(self.path, "rb") as a, open(config.DEFAULTS, "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["config.json"])

    def test_a_config_of_the_user_is_not_copied_over(self):
        self.user({"session": {"model": "sonnet"}})
        before = os.stat(self.path)
        self.assertFalse(config.first_config(self.path))
        self.assertEqual(os.stat(self.path).st_mtime_ns, before.st_mtime_ns)
        user, kit = config.read(self.path)
        self.assertEqual(config.session(kit, user, "web")["model"], "sonnet")

    def test_a_field_of_a_later_release(self):
        f = self.fields({"session": {"model": "sonnet"}})
        self.assertEqual(f["fallback_model"], None)
        self.assertEqual(f["tools"], None)
        with open(self.path) as fh:
            self.assertEqual(json.load(fh), {"session": {"model": "sonnet"}})


class TheChecks(Folder):
    def refused(self, doc_or_text, *words):
        if isinstance(doc_or_text, str):
            self.put(self.path, doc_or_text)
        else:
            self.user(doc_or_text)
        with open(self.path, "rb") as f:
            before = f.read()
        with self.assertRaises(ConfigError) as e:
            config.read(self.path)
        for w in (self.path,) + words:
            self.assertIn(w, str(e.exception))
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)
        return str(e.exception)

    def test_a_broken_file(self):
        self.refused('{"session": {"model": "sonnet",}}', "line 1, column 31")

    def test_a_field_the_kit_does_not_know(self):
        self.refused({"projects": {"web": {"folder": "/w", "modle": "opus"}}}, "projects.web.modle")
        self.refused({"sessions": {}}, "sessions")

    def test_a_window_that_is_not_a_number(self):
        self.refused({"projects": {"web": {"folder": "/w", "compact_window": "big"}}}, "projects.web.compact_window",
                     "big")

    def test_a_folder_is_a_path_from_the_root_or_the_home(self):
        for bad in ("src/web", "./web", "~web", "", 5):
            self.refused({"projects": {"web": {"folder": bad}}}, "projects.web.folder", "a path from / or ~/")
        for good in ("/w", "~", "~/src/web"):
            self.user({"projects": {"web": {"folder": good}}})
            self.assertEqual(config.read(self.path)[0]["projects"]["web"]["folder"], good)

    def test_a_window_is_a_whole_number_of_at_most_8_digits(self):
        """a size under 100000 is the start's to refuse, for that session alone (one-compact-window, decision 2)"""
        for bad in (True, 1.5, 0, -1, 100000000):
            self.refused({"session": {"compact_window": bad}}, "session.compact_window")
        for good in (99999999, 90000):
            self.assertEqual(self.fields({"session": {"compact_window": good}})["compact_window"], good)

    def test_a_window_by_the_model(self):
        for bad in ({}, {"haiku": "big"}, {"haiku": 0}, {"a b": 1000}, [113000], {"haiku": True}):
            self.refused({"session": {"compact_window": bad}}, "session.compact_window")
        w = {"haiku": 133000, "opus": None, "*": 256000}
        self.assertEqual(self.fields({"session": {"compact_window": w}})["compact_window"], w)

    def test_the_hard_window_is_gone(self):
        """context_window in a file of the kit's version, in any group, is refused by name, with the edit"""
        for doc, place in (({"projects": {"web": {"folder": "/w", "context_window": 132000}}}, "projects.web"),
                           ({"session": {"context_window": None}}, "session"),
                           ({"agents": {"big": {"context_window": {"*": 200000}}}}, "agents.big"),
                           ({"projects": {"web": {"folder": "/w", "context_window": 132000,
                                                  "compact_window": 200000}}}, "projects.web")):
            doc["version"] = config.defaults()["version"]
            self.assertEqual(self.refused(doc, place),
                             "%s: %s.context_window is gone: compact_window in its place, with the same value"
                             % (self.path, place))

    def test_the_hard_window_in_a_description(self):
        with self.assertRaises(ConfigError) as e:
            config.agent_fields({"model": "opus", "context_window": 132000}, "/k/agents/mine.json")
        self.assertIn("context_window is gone: compact_window in its place", str(e.exception))
        self.assertIn("/k/agents/mine.json", str(e.exception))

    def test_a_model_with_a_space_or_a_quote(self):
        self.refused({"projects": {"web": {"folder": "/w", "model": "opus x"}}}, "model", '"opus x"')
        self.refused({"session": {"effort": "lo'w"}}, "effort")

    def test_other_values_not_allowed(self):
        self.refused({"session": {"output_style": "a\"b"}}, "output_style")
        self.refused({"session": {"permission_mode": "yolo"}}, "permission_mode")
        self.refused({"session": {"engine": "nobody"}}, "engine")      # an engine the kit has no module for
        self.assertEqual(config.defaults()["session"]["engine"], "claude")
        self.refused({"session": {"env": {"A B": "x"}}}, "env")
        self.refused({"projects": {"web": {"folder": "/w", "repo": "nope"}}}, "repo")
        self.refused({"projects": {"-web": {"folder": "/w"}}}, "-web")

    def test_the_fields_of_a_prompt_and_the_tools(self):
        for bad in ("prompt.md", "kit", "claude"):
            self.refused({"version": 2, "session": {"system_prompt": bad}}, "system_prompt", "a path from / or ~/")
        self.refused({"session": {"system_prompt_append": "kit"}}, "system_prompt_append")
        self.refused({"session": {"tools": "Read,Bash"}}, "tools")
        self.refused({"session": {"mcp_servers": {"docs": "npx docs"}}}, "mcp_servers")
        self.refused({"session": {"bundled_skills_off": ["a b"]}}, "bundled_skills_off")
        self.refused({"session": {"name_prefix": "my name"}}, "name_prefix")
        good = {"system_prompt": "~/prompts/kit.md", "system_prompt_append": "/p/more.md", "tools": ["Read", "Bash"],
                "mcp_servers": {"docs": {"command": "docs-server", "env": {"TOKEN": "x"}}}, "mcp_strict": True,
                "bundled_skills": False, "bundled_skills_off": ["simplify"], "name_prefix": "my",
                "name_postfix": "a1"}
        f = self.fields({"version": 2, "session": good})
        self.assertEqual({k: f[k] for k in good}, good)

    def test_an_agent(self):
        self.refused({"agents": []}, "agents")
        self.refused({"agents": {"-x": {}}}, "agents.-x")
        self.refused({"agents": {"cheap": {"modle": "haiku"}}}, "agents.cheap.modle")
        self.refused({"agents": {"cheap": {"folder": "/w"}}}, "agents.cheap.folder")
        self.refused({"agents": {"cheap": {"role": "role.md"}}}, "agents.cheap.role")
        self.refused({"version": 3, "profiles": {}}, "profiles")
        self.refused({"version": 3, "projects": {"web": {"folder": "/w", "profile": "cheap"}}},
                     "projects.web.profile")
        user, _ = config.read(self.user({"agents": {"cheap": {"model": "haiku", "role": "~/r.md"}},
                                         "projects": {"web": {"folder": "/w", "agent": "cheap"}}}))
        self.assertEqual(config.agent(user, "cheap"), {"model": "haiku", "role": "~/r.md", "agent": "cheap"})
        with self.assertRaises(ConfigError) as e:
            config.agent(user, "fast", {}.get, ["dev"])
        self.assertIn("cheap", str(e.exception))

    def test_a_key_given_twice(self):
        self.refused('{"session": {"model": "opus", "model": "haiku"}}', "model")

    def test_a_wrong_variable_or_server_is_named_and_no_value_is_printed(self):
        """the message of a wrong env or mcp_servers would else print the layer's other values, keys among them"""
        servers = {"docs": {"type": "http", "url": "https://docs.example/mcp",
                            "headers": {"Authorization": "Bearer tok_secret"}}}
        for group, said, hidden in (
                ({"env": {"TOKEN": "tok_secret", "COUNT": 5}}, "session.env: the value of COUNT is", ("TOKEN",)),
                ({"env": {"TOKEN": "tok_secret", "A": 1, "B": None}}, "session.env: the value of A, B is", ("TOKEN",)),
                ({"env": {"TOKEN": "tok_secret", "tok_secret=1": "x"}}, "session.env: 1 of its names is", ("TOKEN",)),
                ({"env": {"A": 1, "pw tok_secret": "x"}}, "session.env: the value of A and 1 of its names is", ()),
                ({"env": "tok_secret"}, "session.env: a value that is no object is", ()),
                ({"env": ["tok_secret"]}, "session.env: a value that is no object is", ()),
                ({"mcp_servers": dict(servers, db="tok_secret")}, "session.mcp_servers: the value of db is",
                 ("docs", "Bearer", "https://docs.example")),
                ({"mcp_servers": dict(servers, db={})}, "session.mcp_servers: the value of db is", ("docs", "Bearer")),
                ({"mcp_servers": dict(servers, **{"a b": {"command": "tok_secret"}})},
                 "session.mcp_servers: 1 of its names is", ("docs", "Bearer", "a b")),
                ({"mcp_servers": "tok_secret"}, "session.mcp_servers: a value that is no object is", ())):
            message = self.refused({"session": group}, said + " not allowed; it must be ")
            for word in ("tok_secret",) + hidden:
                self.assertNotIn(word, message.replace(self.path, ""), group)
        for doc, said in (
                ({"projects": {"web": {"folder": "/w", "env": {"TOKEN": "tok_secret", "N": 1}}}},
                 "projects.web.env: the value of N is not allowed"),
                ({"agents": {"cheap": {"mcp_servers": dict(servers, db=5)}}},
                 "agents.cheap.mcp_servers: the value of db is not allowed"),
                ({"session": {"env": {"TOKEN": "tok_secret", "NUL": "tok_secret\0"}}},
                 "session.env: the value of NUL is not allowed")):
            self.assertNotIn("tok_secret", self.refused(doc, said))
        # a name is not hidden, only a value: a name of the right form is said, whatever it is
        self.refused({"session": {"mcp_servers": {"sk-like-a-key": 1}}}, "the value of sk-like-a-key is")
        # an agent's description is checked by the same road
        with self.assertRaises(ConfigError) as e:
            config.agent_fields({"mcp_servers": dict(servers, db=[])}, "agents/x.json")
        self.assertIn("agents/x.json.mcp_servers: the value of db is not allowed", str(e.exception))
        self.assertNotIn("tok_secret", str(e.exception))
        # a field that holds no key is said as it was
        self.refused({"session": {"mcp_strict": "yes"}}, 'session.mcp_strict: "yes" is not allowed')


class TheLayers(Folder):
    def test_a_project_with_only_its_folder(self):
        f = self.fields({"projects": {"web": {"folder": "/w"}}})
        kit = config.defaults()["session"]
        self.assertEqual(f, kit)

    def test_a_project_over_the_user_over_the_defaults(self):
        f = self.fields({"session": {"model": "sonnet", "effort": "high"},
                         "projects": {"web": {"folder": "/w", "model": "opus"}}})
        self.assertEqual((f["model"], f["effort"]), ("opus", "high"))

    def test_the_project_over_its_agent_and_the_key_s_agent_over_the_project(self):
        w = {"haiku": 133000, "*": 256000}
        agents = {"dev": {"compact_window": w, "plugins": ["dev"], "env": {"A": "1", "B": "1"}},
                  "cheap": {"model": "haiku", "effort": "low"}}
        doc = {"session": {"model": "opus", "plugins": ["all"]},
               "projects": {"web": {"folder": "/w", "agent": "dev", "compact_window": 400000, "plugins": ["openspec"],
                                    "env": {"B": "2"}},
                            "api": {"folder": "/a", "agent": "cheap", "model": "sonnet"},
                            "old": {"folder": "/o", "agent": "cheap"},
                            "none": {"folder": "/n", "agent": None, "effort": "max"}}}
        user, kit = config.read(self.user(doc))

        def of(name, layer=None, entry=None):
            return config.fields(kit, user, name, layer, agents.get, lambda: agents, entry)
        f = of("web")
        self.assertEqual((f["compact_window"], f["agent"]), (400000, "dev"))
        self.assertEqual(f["plugins"], ["openspec", "dev"])                 # as before: the project's, the agent's
        self.assertEqual(f["env"], {"A": "1", "B": "2"})
        f = of("api")
        self.assertEqual((f["model"], f["effort"], f["agent"]), ("sonnet", "low", "cheap"))
        self.assertEqual(of("old")["model"], "haiku")                       # the agent over the user's session
        f = of("api", {"agent": "cheap"})                                   # the key's agent over the project
        self.assertEqual((f["model"], f["agent"]), ("haiku", "cheap"))
        f = of("web", {"agent": "dev"})
        self.assertEqual((f["compact_window"], f["env"]), (w, {"A": "1", "B": "1"}))
        f = of("none")
        self.assertEqual((f["agent"], f["effort"], f["model"]), (None, "max", "opus"))
        f = of("new", entry={"folder": "/x", "agent": "dev", "compact_window": 300000})   # not in the config yet
        self.assertEqual((f["compact_window"], f["agent"]), (300000, "dev"))
        user2, _ = config.read(self.user({"session": {"agent": "cheap"}, "projects": {"web": {"folder": "/w",
                                                                                              "effort": "high"}}}))
        f = config.fields(kit, user2, "web", None, agents.get, lambda: agents)      # the session's agent
        self.assertEqual((f["model"], f["effort"], f["agent"]), ("haiku", "high", "cheap"))
        self.assertNotIn("folder", f)
        a, b = {"type": "http", "url": "https://a.example/mcp"}, {"type": "http", "url": "https://b.example/mcp"}
        served = {"srv": {"mcp_servers": {"docs": a, "db": a}, "model": "haiku", "compact_window": 256000}}
        user3, _ = config.read(self.user({"session": {"agent": "srv"}, "projects": {
            "web": {"folder": "/w", "mcp_servers": {"db": b}, "model": None, "compact_window": 300000},
            "bare": {"folder": "/b", "agent": None}}}))
        f = config.fields(kit, user3, "web", None, served.get, lambda: served)
        self.assertEqual(f["mcp_servers"], {"docs": a, "db": b})            # joined by the name, the project's own
        self.assertEqual((f["model"], f["compact_window"]), (None, 300000))  # a project's null clears its agent's
        f = config.fields(kit, user3, "bare", None, served.get, lambda: served)
        self.assertEqual((f["agent"], f["mcp_servers"]), (None, {}))        # a project's null agent: no agent

    def test_a_window_of_a_layer_is_replaced_whole(self):
        """an upper layer's object is replaced by a lower layer's number, and the other way; null clears it"""
        w = {"haiku": 133000, "*": 256000}
        f = self.fields({"session": {"compact_window": w}, "projects": {"web": {"folder": "/w",
                                                                                "compact_window": 200000}}})
        self.assertEqual(f["compact_window"], 200000)
        f = self.fields({"session": {"compact_window": 200000}, "projects": {"web": {"folder": "/w",
                                                                                     "compact_window": w}}})
        self.assertEqual(f["compact_window"], w)
        f = self.fields({"session": {"compact_window": w}, "projects": {"web": {"folder": "/w",
                                                                                "compact_window": None}}})
        self.assertEqual(f["compact_window"], None)

    def test_the_servers_are_joined_by_the_name(self):
        """mcp-in-config, decision 1: the upper layer's server for a name in both; an empty object adds nothing"""
        a, b, c = {"command": "a"}, {"command": "b"}, {"command": "c"}
        f = self.fields({"session": {"mcp_servers": {"docs": a, "db": b}},
                         "projects": {"web": {"folder": "/w", "mcp_servers": {"db": c, "board": a}}}})
        self.assertEqual(f["mcp_servers"], {"docs": a, "db": c, "board": a})
        f = self.fields({"session": {"mcp_servers": {"docs": a}}, "projects": {"web": {"folder": "/w", "mcp_servers": {}}}})
        self.assertEqual(f["mcp_servers"], {"docs": a})
        self.assertEqual(config.over_agent({"mcp_servers": {"docs": a}}, {"mcp_servers": {"juice": b}})["mcp_servers"],
                         {"docs": a, "juice": b})

    def test_env_is_merged_by_the_name(self):
        f = self.fields({"session": {"env": {"A": "1", "B": "2"}},
                         "projects": {"web": {"folder": "/w", "env": {"B": "3", "C": "4"}}}})
        self.assertEqual(f["env"], {"A": "1", "B": "3", "C": "4"})

    def test_another_project_does_not_count(self):
        f = self.fields({"projects": {"api": {"folder": "/a", "model": "opus"}}}, "web")
        self.assertEqual(f["model"], None)


class TheWrite(Folder):
    def test_a_first_start_of_a_folder(self):
        config.first_config(self.path)
        self.assertEqual(config.add_project(self.path, "web", {"folder": "/root/web"}), {"folder": "/root/web"})
        user, _ = config.read(self.path)
        self.assertEqual(user["projects"], {"web": {"folder": "/root/web"}})
        self.assertEqual(user["session"], config.defaults()["session"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["config.json"])

    def test_an_entry_already_there_is_kept(self):
        self.user({"projects": {"web": {"folder": "/w", "model": "opus"}}})
        self.assertEqual(config.add_project(self.path, "web", {"folder": "/x"}), {"folder": "/w", "model": "opus"})

    def test_a_broken_file_is_not_written(self):
        self.put(self.path, "{")
        with self.assertRaises(ConfigError):
            config.add_project(self.path, "web", {"folder": "/w"})
        with open(self.path) as f:
            self.assertEqual(f.read(), "{")

    def test_an_autostart_is_set_and_taken_out(self):
        self.user({"version": 2, "projects": {"web": {"folder": "/w"}}})
        kit = {"version": 2}
        self.assertEqual(config.set_autostart(self.path, "web", ["dev"], kit), {"folder": "/w", "autostart": ["dev"]})
        self.assertEqual(config.set_autostart(self.path, "web", None, kit), {"folder": "/w"})
        self.assertEqual(config.read_json(self.path), {"version": 2, "projects": {"web": {"folder": "/w"}}})
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        with self.assertRaises(ConfigError):
            config.set_autostart(self.path, "api", True, kit)

    def test_an_autostart_is_not_set_in_a_file_of_an_older_version(self):
        # set_autostart does not migrate: a file older than the kit is refused, byte for byte as it was
        for doc in ({"projects": {"web": {"folder": "/w"}}}, {"version": 1, "projects": {"web": {"folder": "/w"}}}):
            self.put(self.path, json.dumps(doc) + "  \n")
            with open(self.path, "rb") as f:
                before = f.read()
            with self.assertRaises(ConfigError) as e:
                config.set_autostart(self.path, "web", True, {"version": 2})
            self.assertIn("version 1, older than the kit's 2: bring it to the kit's version first (kit setup)", str(e.exception))
            with open(self.path, "rb") as f:
                self.assertEqual(f.read(), before)
            self.assertEqual(os.listdir(os.path.dirname(self.path)), ["config.json"])


class TheServerChange(Folder):
    """mcp-in-config, decision 2: one server of a layer written in one pass"""
    S = {"command": "docs-server"}

    def bytes(self):
        with open(self.path, "rb") as f:
            return f.read()

    def test_a_refusal_on_a_config_of_an_older_version(self):
        self.user({"version": 2, "projects": {"web": {"folder": "/w", "mcp_servers": {"docs": self.S}}}})
        before, kit = self.bytes(), config.defaults()

        def refuse(have):
            raise ConfigError("there already")
        with self.assertRaises(ConfigError):
            config.server_change(self.path, kit, "projects", "web", "docs", self.S, refuse)
        self.assertEqual(self.bytes(), before)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["config.json"])
        _, written, kept = config.server_change(self.path, kit, "session", None, "docs", self.S)
        self.assertEqual((written, kept), (True, self.path + ".v2"))
        with open(kept, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(config.read_json(self.path)["version"], kit["version"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_a_file_of_a_later_version(self):
        kit = config.defaults()
        self.user({"version": kit["version"] + 1})
        before = self.bytes()
        with self.assertRaises(ConfigError) as e:
            config.server_change(self.path, kit, "session", None, "docs", self.S)
        self.assertIn("kit update", str(e.exception))
        self.assertEqual(self.bytes(), before)

    def test_nothing_to_write(self):
        self.user({"version": 2, "session": {"mcp_servers": {"docs": self.S}}})
        before = self.bytes()
        _, written, kept = config.server_change(self.path, config.defaults(), "session", None, "docs", self.S,
                                                lambda have: False)
        self.assertEqual((written, kept, self.bytes()), (False, None, before))

    def test_a_removal_takes_out_what_it_leaves_empty(self):
        kit = config.defaults()
        self.user({"version": kit["version"], "agents": {"a": {"mcp_servers": {"docs": self.S}},
                                                         "b": {"model": "opus", "mcp_servers": {"docs": self.S}}}})
        config.server_change(self.path, kit, "agents", "a", "docs")
        config.server_change(self.path, kit, "agents", "b", "docs")
        self.assertEqual(config.read_json(self.path)["agents"], {"b": {"model": "opus"}})


# a release of version 2 for the tests: the model's default changed, a field renamed and one dropped
STEPS = ((2, (("default", "session.model", "haiku", "sonnet"),
              ("default", "session.context_window", {"haiku": 113000, "*": 200000}, {"*": 180000}),
              ("rename", "session.effort", "effort_level"),
              ("drop", "user.claude_ai_connectors"))),)


class TheMigration(Folder):
    def kit(self, version=2):
        return {"version": version, "user": {}, "session": {}, "projects": {}}

    def test_a_default_the_user_kept_takes_the_new_one(self):
        doc = {"version": 1, "session": {"model": "haiku", "context_window": {"*": 200000, "haiku": 113000}}}
        new, done = config.migrate(doc, self.kit(), STEPS)
        self.assertEqual(new, {"version": 2, "session": {"model": "sonnet", "context_window": {"*": 180000}}})
        self.assertEqual(done[0], {"version": 1, "to": 2})
        self.assertIn({"set": "session.model", "from": "haiku", "to": "sonnet"}, done)
        self.assertEqual(doc["session"]["model"], "haiku")

    def test_a_value_the_user_changed_is_kept(self):
        doc = {"session": {"model": "opus", "context_window": 132000}, "projects": {"web": {"folder": "/w",
                                                                                          "model": "haiku"}}}
        new, done = config.migrate(doc, self.kit(), STEPS)
        self.assertEqual(new["session"], {"model": "opus", "context_window": 132000})
        self.assertEqual(new["projects"]["web"]["model"], "haiku")
        self.assertEqual(done, [{"version": 1, "to": 2}])

    def test_a_rename_and_a_drop_reach_the_projects(self):
        doc = {"version": 1, "user": {"claude_ai_connectors": True}, "session": {"effort": "high"},
               "projects": {"web": {"folder": "/w", "effort": "max"}}}
        new, done = config.migrate(doc, self.kit(), STEPS)
        self.assertEqual(new, {"version": 2, "user": {}, "session": {"effort_level": "high"},
                               "projects": {"web": {"folder": "/w", "effort_level": "max"}}})
        self.assertIn({"rename": "projects.web.effort", "to": "effort_level"}, done)
        self.assertIn({"drop": "user.claude_ai_connectors", "value": True}, done)

    def test_true_is_not_1(self):
        new, done = config.migrate({"session": {"x": True}}, self.kit(),
                                   ((2, (("default", "session.x", 1, 2),)),))
        self.assertEqual((new["session"], len(done)), ({"x": True}, 1))

    def test_a_copy_of_the_kit_s_version_or_later_is_left(self):
        for doc in ({"version": 2, "session": {"model": "haiku"}}, {"version": 3}, {"version": "2"}):
            self.assertEqual(config.migrate(doc, self.kit(), STEPS), (doc, []))
        self.assertEqual(config.migrate({"session": {"model": "haiku"}}, self.kit(1), STEPS)[1], [])

    def test_upgrade_keeps_the_old_file(self):
        self.user({"session": {"model": "haiku"}})
        with open(self.path, "rb") as f:
            before = f.read()
        done = config.upgrade(self.path, self.kit(), STEPS)
        self.assertEqual(len(done), 2)
        with open(self.path + ".v1", "rb") as f:
            self.assertEqual(f.read(), before)
        with open(self.path) as f:
            self.assertEqual(json.load(f), {"version": 2, "session": {"model": "sonnet"}})
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(config.upgrade(self.path, self.kit(), STEPS), [])
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))), ["config.json", "config.json.v1"])

    def test_a_kept_file_already_there_stays(self):
        self.put(self.path + ".v1", "older")
        self.user({"session": {"model": "haiku"}})
        config.upgrade(self.path, self.kit(), STEPS)
        with open(self.path + ".v1") as f:
            self.assertEqual(f.read(), "older")

    def test_a_migration_check_refuses_is_not_written(self):
        self.user({"session": {"model": "haiku"}})
        with self.assertRaises(ConfigError):
            config.upgrade(self.path, self.kit(), ((2, (("rename", "session.model", "modle"),)),))
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["config.json"])

    def test_read_brings_the_copy_to_the_version_but_not_the_file(self):
        self.user({"version": 1, "session": {"model": "haiku"}})
        self.assertEqual(config.read(self.path)[0]["version"], config.defaults()["version"])
        self.assertEqual(config.read(self.path)[0]["session"], {"model": None})
        with open(self.path) as f:
            self.assertEqual(json.load(f)["version"], 1)
        with self.assertRaises(ConfigError):
            self.user({"version": 0})
            config.read(self.path)

    def test_the_profiles_become_agents(self):
        doc = {"version": 2, "profiles": {"kit": {"agent": "dev", "model": "opus"}, "cheap": {"model": "haiku"},
                                          "big": {"compact_window": 100000}, "wide": {"context_window": 200000}},
               "projects": {"a": {"folder": "/a", "profile": "kit"},
                            "b": {"folder": "/b", "profile": "cheap", "agent": "qa", "model": "opus",
                                  "context_window": 132000},
                            "c": {"folder": "/c", "profile": "kit", "agent": "qa"},
                            "d": {"folder": "/d", "profile": None, "agent": "qa"},
                            "e": {"folder": "/e", "profile": "big", "agent": "qa", "context_window": 132000},
                            "f": {"folder": "/f", "profile": "wide", "agent": "qa", "compact_window": 150000},
                            "g": {"folder": "/g", "profile": "wide"}}}
        new, done = config.migrate(doc, config.defaults(), config.MIGRATIONS)
        self.assertEqual(new, {
            "version": 5,
            "agents": {"kit": {"agent": "dev", "model": "opus"}, "cheap": {"model": "haiku"},
                       "big": {"compact_window": 100000}, "wide": {"compact_window": 200000}},
            "projects": {"a": {"folder": "/a", "agent": "kit"},
                         "b": {"folder": "/b", "agent": "qa", "model": "haiku", "compact_window": 132000},
                         "c": {"folder": "/c", "agent": "kit"},
                         "d": {"folder": "/d", "agent": "qa"},
                         "e": {"folder": "/e", "agent": "qa", "compact_window": 100000},
                         # the profile's window over the project's own, as the session had it before
                         "f": {"folder": "/f", "agent": "qa", "compact_window": 200000},
                         "g": {"folder": "/g", "agent": "wide"}}})
        config.check(new, "config.json")
        self.assertIn({"rename": "profiles.kit", "to": "agents.kit"}, done)
        self.assertIn({"rename": "projects.a.profile", "to": "agent", "value": "kit"}, done)
        self.assertIn({"put": "profiles.cheap", "into": "projects.b"}, done)
        self.assertIn({"move": "agents.wide.context_window", "to": "agents.wide.compact_window", "from": 200000,
                       "value": 200000}, done)
        self.assertEqual(config.migrate({"version": 2}, config.defaults(), config.MIGRATIONS)[0], {"version": 5})

    def test_the_connectors_turned_on_for_the_user(self):
        """4: the old default false becomes true; a false the user wrote over another value is not there to tell
        apart, so false becomes true as well; a true stays"""
        for old, new in ((False, True), (True, True)):
            doc = {"version": 3, "user": {"claude_ai_connectors": old}}
            self.assertEqual(config.migrate(doc, config.defaults(), config.MIGRATIONS)[0],
                             {"version": 5, "user": {"claude_ai_connectors": new}})

    def five(self, doc):
        return config.migrate(doc, config.defaults(), config.MIGRATIONS)

    def test_the_hard_window_becomes_the_soft_one(self):
        """5: in session, each project and each group of agents; null too; the soft one there already is kept"""
        w = {"haiku": 133000, "*": 256000}
        doc = {"version": 4, "session": {"context_window": 132000},
               "projects": {"web": {"folder": "/w", "context_window": None},
                            "api": {"folder": "/a", "compact_window": 200000, "context_window": None},
                            "cli": {"folder": "/c", "compact_window": None, "context_window": 150000},
                            "doc": {"folder": "/d", "model": "opus"}},
               "agents": {"design": {"context_window": w}, "qa": {"model": "haiku"}}}
        new, done = self.five(doc)
        self.assertEqual(new, {"version": 5, "session": {"compact_window": 132000},
                               "projects": {"web": {"folder": "/w", "compact_window": None},
                                            "api": {"folder": "/a", "compact_window": 200000},
                                            "cli": {"folder": "/c", "compact_window": 150000},
                                            "doc": {"folder": "/d", "model": "opus"}},
                               "agents": {"design": {"compact_window": w}, "qa": {"model": "haiku"}}})
        config.check(new, "config.json")
        self.assertEqual(done, [{"version": 4, "to": 5},
                                {"move": "session.context_window", "to": "session.compact_window", "from": 132000,
                                 "value": 132000},
                                {"move": "projects.web.context_window", "to": "projects.web.compact_window",
                                 "from": None, "value": None},
                                {"drop": "projects.api.context_window", "value": None, "kept": 200000},
                                {"move": "projects.cli.context_window", "to": "projects.cli.compact_window",
                                 "from": 150000, "value": 150000},
                                {"move": "agents.design.context_window", "to": "agents.design.compact_window",
                                 "from": w, "value": w}])
        self.assertEqual(doc["session"], {"context_window": 132000})

    def test_both_set_keep_the_soft_one(self):
        new, done = self.five({"version": 4, "projects": {"web": {"folder": "/w", "context_window": 132000,
                                                                   "compact_window": 200000}}})
        self.assertEqual(new["projects"]["web"], {"folder": "/w", "compact_window": 200000})
        self.assertIn({"drop": "projects.web.context_window", "value": 132000, "kept": 200000}, done)

    def test_the_fields_added_at_version_4_are_kept(self):
        """ask_first and autostart came at version 4 with no step: the step to 5 leaves them as they are"""
        doc = {"version": 4,
               "session": {"ask_first": ["mcp__kit__start"], "context_window": 132000},
               "agents": {"system": {"ask_first": ["mcp__kit__stop"], "context_window": {"*": 256000}}},
               "projects": {"web": {"folder": "/w", "autostart": True, "ask_first": []}}}
        new, _ = self.five(doc)
        self.assertEqual(new, {"version": 5,
                               "session": {"ask_first": ["mcp__kit__start"], "compact_window": 132000},
                               "agents": {"system": {"ask_first": ["mcp__kit__stop"], "compact_window": {"*": 256000}}},
                               "projects": {"web": {"folder": "/w", "autostart": True, "ask_first": []}}})
        config.check(new, "/c.json")

    def test_a_size_under_the_least_is_raised(self):
        for old, new in ((90000, 100000), ({"haiku": 90000, "*": 200000}, {"haiku": 100000, "*": 200000}),
                         (1, 100000), (100000, 100000), (99999999, 99999999)):
            moved, done = self.five({"version": 4, "projects": {"web": {"folder": "/w", "context_window": old}}})
            self.assertEqual(moved["projects"]["web"]["compact_window"], new)
            self.assertIn({"move": "projects.web.context_window", "to": "projects.web.compact_window", "from": old,
                           "value": new}, done)
        self.assertEqual(config.raised(90000), 100000)

    def test_a_value_of_a_wrong_type_reaches_the_check(self):
        """moved as it is: the migration ends with no error of its own, and the check names compact_window"""
        for bad in ("big", True, 1.5, 0, -5, {"haiku": None, "*": "x"}, {"haiku": True}, [132000]):
            new, _ = self.five({"version": 4, "projects": {"web": {"folder": "/w", "context_window": bad}}})
            self.assertEqual(new["projects"]["web"]["compact_window"], bad)
            with self.assertRaises(ConfigError) as e:
                config.check(new, "config.json")
            self.assertIn("projects.web.compact_window", str(e.exception))
        new, _ = self.five({"version": 4, "projects": {"web": {"folder": "/w",
                                                                "context_window": {"haiku": None, "*": 90000}}}})
        self.assertEqual(new["projects"]["web"]["compact_window"], {"haiku": None, "*": 100000})
        config.check(new, "config.json")
        # a group that is no object is the check's to name, not the step's
        self.assertEqual(self.five({"version": 4, "agents": {"x": 5}, "projects": {"web": 7}})[0],
                         {"version": 5, "agents": {"x": 5}, "projects": {"web": 7}})

    def test_each_version_is_brought_to_5_and_kept(self):
        for version in (1, 2, 3, 4):
            self.user({"version": version, "session": {"context_window": 132000},
                       "projects": {"web": {"folder": "/w", "context_window": 90000}}})
            with open(self.path, "rb") as f:
                before = f.read()
            done = config.upgrade(self.path, config.defaults())
            self.assertEqual(done[0], {"version": version, "to": 5})
            with open(self.path) as f:
                doc = json.load(f)
            self.assertEqual(doc["version"], 5)
            self.assertEqual(doc["session"], {"compact_window": 132000})
            self.assertEqual(doc["projects"]["web"], {"folder": "/w", "compact_window": 100000})
            self.assertNotIn("context_window", json.dumps(doc))
            with open("%s.v%d" % (self.path, version), "rb") as f:
                self.assertEqual(f.read(), before)

    def test_the_kit_s_migrations(self):
        """each change is known, the last version is the defaults', and a default changed last is the defaults'"""
        kit, last = config.defaults(), {}
        self.assertEqual(kit["version"], max([1] + [to for to, _ in config.MIGRATIONS]))
        self.assertEqual([to for to, _ in config.MIGRATIONS], sorted({to for to, _ in config.MIGRATIONS}))
        for to, changes in config.MIGRATIONS:
            for step in changes:
                self.assertIn(step[0], ("default", "rename", "drop", "agents", "window"))
                if step[0] == "default":
                    last[step[1]] = step[3]
        for place, value in last.items():
            group, _, field = place.partition(".")
            if field not in config.GONE:
                self.assertEqual(kit[group][field], value, place)

    def test_a_change_of_the_defaults_has_a_new_version(self):
        """the defaults of each version, by their hash: a stop before a release changes a default without a
        migration"""
        kit = config.defaults()
        h = hashlib.sha256(json.dumps(kit, sort_keys=True).encode()).hexdigest()[:16]
        self.assertEqual(DEFAULTS_HASH.get(kit["version"]), h,
                         "kit/defaults.json changed (its hash is %s). A changed default, a renamed or dropped field: "
                         "a new version, its steps in config.MIGRATIONS, its hash here. A new field only: this "
                         "version's hash here" % h)


# the version of kit/defaults.json: the hash of its fields
DEFAULTS_HASH = {1: "87c312ac4dc180a7", 2: "f78654f308e48d42", 3: "aa78e1d10c8ef2ca", 4: "8d40d96b9ed41bf9",
                 5: "b5e8e9d6448bdec9"}


class TheOldFiles(Folder):
    def test_printf_q_forms(self):
        self.assertEqual(quoted.parse_q(r"A=a\ b B='x y' C=$'1\n2\t\x41\101\'' D= E=c\'d"),
                         {"A": "a b", "B": "x y", "C": "1\n2\tAA'", "D": "", "E": "c'd"})
        self.assertEqual(quoted.parse_q("ID=ab12\nNAME=web\nDIR=/h/web\n"),
                         {"ID": "ab12", "NAME": "web", "DIR": "/h/web"})
        for bad in ("A=$(id)", "A=`id`", "A=x;id", "nokey", "A='open"):
            with self.assertRaises(ValueError):
                quoted.parse_q(bad)

    def test_an_old_project_file(self):
        conf = os.path.join(self.dir, "agent-kit")
        was = self.put(os.path.join(conf, "projects", "web.env"),
                       "MODEL=sonnet EFFORT=high SUBM=haiku SUBE=low WIN=400k SUBS=manual SUBTXT='' "
                       "ENVS=$'GH_TOKEN=abc\\nX=1' TOOLS=Bash\\,Read ROLE=development\n")
        e = old.read_old(conf, "web", "/h/web")
        self.assertEqual(e, {"folder": "/h/web", "compact_window": 400000, "env": {"GH_TOKEN": "abc", "X": "1"}})
        self.assertTrue(os.path.isfile(was))

    def test_a_wrong_line_or_word_of_an_old_file_is_not_printed(self):
        """a line of ENVS or a word of the file that is not KEY=VALUE may be a key pasted alone"""
        conf = os.path.join(self.dir, "agent-kit")
        path = os.path.join(conf, "projects", "web.env")
        for text, said in (("MODEL=opus ENVS=$'A=1\\n\\ntok_secret'\n", "ENVS: line 3 is not KEY=VALUE"),
                           ("MODEL=opus ENVS=$'9tok_secret=1'\n", "ENVS: line 1 is not KEY=VALUE"),
                           ("MODEL=opus\ntok_secret\n", "word 2 is not KEY=VALUE"),
                           ("MODEL=opus EFFORT=high 9tok_secret=1\n", "word 3 is not KEY=VALUE")):
            self.put(path, text)
            with self.assertRaises(ConfigError) as e:
                old.read_old(conf, "web", "/h/web")
            self.assertEqual(str(e.exception), "%s: %s" % (path, said), text)

    def test_an_old_window_by_default(self):
        conf = os.path.join(self.dir, "agent-kit")
        for win in ("''", "default"):
            self.put(os.path.join(conf, "projects", "web.env"), "MODEL=opus WIN=%s\n" % win)
            self.assertEqual(old.read_old(conf, "web", "/h/web"), {"folder": "/h/web"})

    def test_a_profile_with_that_folder(self):
        conf = os.path.join(self.dir, "agent-kit")
        folder = os.path.join(self.dir, "web")
        os.makedirs(folder)
        self.put(os.path.join(conf, "profiles", "zz99.env"), "ID=zz99\nNAME=other\nDIR=/elsewhere\nMODEL=opus\n")
        self.put(os.path.join(conf, "profiles", "ab12.env"),
                 "ID=ab12\nNAME=web\nDIR=%s\nROLE=bare\nMODE=qa\nMODEL=sonnet\nLAUNCH=code-server\n" % folder)
        self.assertEqual(old.read_old(conf, "web", folder), {"folder": folder})

    def test_the_old_autostart(self):
        conf = os.path.join(self.dir, "agent-kit")
        for value, field in (("yes", {"autostart": True}), ("no", {"autostart": False}), ("''", {}), ("maybe", {})):
            self.put(os.path.join(conf, "projects", "web.env"), "MODEL=opus AUTOSTART=%s\n" % value)
            self.assertEqual(old.read_old(conf, "web", "/h/web"), dict({"folder": "/h/web"}, **field))

    def test_no_old_file(self):
        self.assertIsNone(old.read_old(os.path.join(self.dir, "agent-kit"), "web", "/h/web"))

    def test_an_old_file_with_a_value_not_allowed(self):
        conf = os.path.join(self.dir, "agent-kit")
        p = self.put(os.path.join(conf, "projects", "web.env"), "WIN=$'a b'\n")
        with self.assertRaises(ConfigError) as e:
            old.read_old(conf, "web", "/h/web")
        self.assertIn(p, str(e.exception))
        self.assertIn("WIN", str(e.exception))


if __name__ == "__main__":
    unittest.main()
