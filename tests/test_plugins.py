"""test_plugins.py - the kit's plugins (plugins/): each a folder Claude Code takes with --plugin-dir, listed in the
marketplace; a skill in one plugin only; each hook's script there and sound; what the hooks give (the rules, the deny
of qa); the cases of the gate owner-run (tests/owner-run.test.sh, tests/owner-stop.test.sh); the program of the
plugin openspec, with a made-up install script.
    python3 -m unittest discover -s tests"""
import importlib.machinery, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, unittest

from kit import config, engines, plan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINS = os.path.join(ROOT, "content", "plugins")


def build_module():
    """content/build as a module"""
    loader = importlib.machinery.SourceFileLoader("content_build", os.path.join(ROOT, "content", "build"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


BUILT = build_module().build(os.path.join(ROOT, "content"))     # {path: text} of a new build of the kit's content
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
HOOK_FILE = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}/([^\"' ]+)")
# the programs the gate's tests link into their PATH; bwrap is not one: its cases are skipped without it
GATE_TOOLS = ("bash", "sh", "sed", "sha256sum", "cut", "cat", "mkdir", "mv", "rm", "cp", "id", "date", "readlink",
              "stat", "cmp", "diff", "grep", "tail", "head", "mktemp", "python3", "dirname", "timeout")


def plugins():
    """each folder of plugins/: (its name, its path)"""
    for n in sorted(os.listdir(PLUGINS)):
        p = os.path.join(PLUGINS, n)
        if os.path.isdir(p):
            yield n, p


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def header(path):
    """the fields of a markdown file's header between the two --- lines; a value in double quotes, as YAML allows
    (a skill copied from elsewhere), without them"""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    fields = dict(l.split(": ", 1) for l in m.group(1).splitlines() if ": " in l) if m else {}
    return {k: v[1:-1] if len(v) > 1 and v[0] == v[-1] == '"' else v for k, v in fields.items()}


class ThePlugins(unittest.TestCase):
    def test_each_folder_is_a_plugin(self):
        found = list(plugins())
        self.assertIn("agent-kit", dict(found))
        for name, path in found:
            self.assertRegex(name, NAME)
            m = load(os.path.join(path, ".claude-plugin", "plugin.json"))
            self.assertEqual(m["name"], name)
            self.assertTrue(m.get("description"), name)

    def test_the_marketplace_lists_each_plugin(self):
        doc = load(os.path.join(ROOT, ".claude-plugin", "marketplace.json"))
        listed = {p["name"]: p for p in doc["plugins"]}
        self.assertEqual(set(listed), {n for n, _ in plugins()})
        for name, path in plugins():
            self.assertEqual(os.path.normpath(os.path.join(ROOT, listed[name]["source"])), path)
            self.assertEqual(listed[name]["description"],
                             load(os.path.join(path, ".claude-plugin", "plugin.json"))["description"])

    def test_a_skill_is_in_one_plugin(self):
        seen = {}
        for name, path in plugins():
            skills = os.path.join(path, "skills")
            for s in sorted(os.listdir(skills)) if os.path.isdir(skills) else ():
                h = header(os.path.join(skills, s, "SKILL.md"))
                self.assertEqual(h.get("name"), s, "%s:%s" % (name, s))
                self.assertTrue(h.get("description"), "%s:%s" % (name, s))
                self.assertNotIn(s, seen, "the skill %s is in %s and in %s" % (s, seen.get(s), name))
                seen[s] = name
                self.assertFalse([k for k in h if k.startswith("role-")], "%s:%s has a role's field" % (name, s))

    def test_the_system_agent(self):
        """control-panel, decision 7: the centre's MCP server alone at the owner's level, each change of it asking the
        owner first; the key comes from the centre's file at each connection and is in no file of the kit"""
        sys.path.insert(0, os.path.join(ROOT, "centre"))
        import centre, mcp   # noqa: E402
        with open(os.path.join(ROOT, "content", "agents", "system.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        config.agent_fields(dict(doc, system_prompt="/system.md"), "system")
        self.assertEqual((doc["system_prompt"], doc.get("role"), doc.get("plugins")), ("system.md", None, None))
        self.assertEqual(doc["tools"], ["AskUserQuestion"])
        self.assertEqual(list(doc["mcp_servers"]), ["kit"])
        kit = doc["mcp_servers"]["kit"]
        self.assertEqual(kit["url"], "http://127.0.0.1:%d/mcp" % centre.DEFAULT_PORT)
        self.assertEqual(kit["headersHelper"], "cat ~/.config/agent-kit/centre/" + centre.SYSTEM_HEADERS)
        self.assertNotIn("Authorization", json.dumps(doc))
        self.assertEqual((doc["mcp_strict"], doc["project_config"], doc["remote_control"],
                          doc["claude_ai_connectors"], doc["claude_ai_plugins"]), (True, False, True, False, False))
        # every tool of the server that changes something asks first; reading is free
        self.assertEqual(sorted(mcp.CHANGES), sorted(n for n, t in mcp.TOOLS.items() if t[0] != "read"))
        self.assertEqual(doc["ask_first"], ["mcp__kit__" + n for n in mcp.CHANGES])
        with open(os.path.join(ROOT, "content", "agents", "system.md"), encoding="utf-8") as fh:
            text = fh.read()
        for n in mcp.TOOLS:
            self.assertIn("`%s`" % n, text)
        self.assertIn("mcp-key system", text)
        f = dict(config.defaults()["session"], **dict(doc, system_prompt="/k/agents/system.md"))
        s = engines.make("agent-kit", {"folder": "/h/.agent-kit"}, f, "ab12", {"agent-kit": "/k/plugins/agent-kit"},
                         texts={"system_prompt": text}, mcp_file="/c/sessions/ab12.mcp.json")
        argv = s["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "AskUserQuestion")
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "user")
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--remote-control", argv)
        self.assertEqual(argv[argv.index("--system-prompt") + 1], text)
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1])["permissions"], {"ask": doc["ask_first"]})
        self.assertEqual(s["mcp"]["content"], {"mcpServers": doc["mcp_servers"]})
        self.assertEqual(s["env"][plan.CONNECTORS_VAR], "false")
        # a machine whose sessions have no Remote Control leaves it to the system agent
        user = {"version": config.defaults()["version"], "session": {"remote_control": False}}
        f = config.over_agent(config.session(config.defaults(), user, "agent-kit"),
                              dict(doc, system_prompt="/k/agents/system.md"))
        self.assertTrue(f["remote_control"])

    def test_no_agent_of_the_kit_starts_a_fork(self):
        """a fork runs on the session's model with its whole conversation, not on the subagents' model: each agent
        that has the tool Agent denies it and turns Claude Code's fork mode off"""
        folder, seen = os.path.join(ROOT, "content", "agents"), []
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(folder, name)) as f:
                d = json.load(f)
            if "Agent" in d.get("tools", []) and "agent" not in d:       # one that names an agent has its fields
                seen.append(name)
                self.assertIn("fork", d["subagents_off"], name)
                self.assertEqual(d["env"].get("CLAUDE_CODE_FORK_SUBAGENT"), "0", name)
                if name != "orchestrator.json":          # it names the model in each call of a subagent
                    self.assertEqual(d.get("subagent_model"), "haiku", name)     # a subagent with no model of its own
                else:
                    self.assertNotIn("subagent_model", d)
        self.assertEqual(seen, ["design.json", "dev.json", "orchestrator.json", "qa.json", "spec.json", "toolsmith.json", "tutor.json"])
        # one built over another has both from it, its own fields laid over
        with open(os.path.join(folder, "dev.json")) as f:
            dev = json.load(f)
        for name in ("dev-haiku", "trader"):
            with open(os.path.join(folder, name + ".json")) as f:
                got = config.over_agent(dev, json.load(f))
            self.assertIn("fork", got["subagents_off"], name)
            self.assertEqual(got["env"].get("CLAUDE_CODE_FORK_SUBAGENT"), "0", name)
            self.assertEqual(got.get("subagent_model"), "haiku", name)

    def test_the_agents_of_the_kit_s_source(self):
        folder, names = os.path.join(ROOT, "content", "agents"), dict(plugins())
        found = sorted(n[:-5] for n in os.listdir(folder) if n.endswith(".json"))
        self.assertEqual(found, ["design", "dev", "dev-haiku", "orchestrator", "qa", "spec", "system", "toolsmith", "trader", "tutor",
                                 "worker-dev", "worker-review"])
        # dev on haiku: the one agent that names a model
        with open(os.path.join(folder, "dev-haiku.json"), encoding="utf-8") as fh:
            haiku = json.load(fh)
        self.assertEqual(haiku, {"agent": "dev", "model": "haiku", "compact_window": 132000})
        config.agent_fields(dict(haiku), "dev-haiku")
        # the trader: dev with its own role, which holds dev's text and the rules of money
        with open(os.path.join(folder, "trader.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"agent": "dev", "role": "trader.md"})
        with open(os.path.join(folder, "trader.md"), encoding="utf-8") as fh:
            role = fh.read()
        with open(os.path.join(folder, "dev.md"), encoding="utf-8") as fh:
            self.assertIn(fh.read().split("---\n", 2)[2], role)
        self.assertIn("never place a real order", role.lower())
        # the cards' workers are another kind (their own short prompt, few tools): tests/test_cards_run.py
        for name in [n for n in found if n not in ("dev-haiku", "trader", "system", "worker-dev",
                                                   "worker-review")]:
            with open(os.path.join(folder, name + ".json"), encoding="utf-8") as fh:
                doc = json.load(fh)
            checked = config.agent_fields(dict(doc, role="/" + doc["role"], system_prompt="/x.md"), name)
            self.assertEqual(checked["plugins"], doc["plugins"])
            # the kit's own prompt in place of Claude Code's, a short list of tools, the web for the subagents only
            self.assertEqual(doc["system_prompt"], "../plugins/agent-kit/system-prompt.md", name)
            self.assertTrue(os.path.exists(os.path.join(folder, doc["system_prompt"])), name)
            self.assertEqual(doc["subagent_tools"], ["WebSearch", "WebFetch"], name)
            self.assertFalse({"WebSearch", "WebFetch", "Workflow", "SendFeedback"} & set(doc["tools"]), name)
            self.assertLessEqual({"ReadNotifications", "SubscribePR", "ListAgents", "PushNotification",
                                  "SendUserFile", "CronCreate", "EnterWorktree"}, set(doc["tools"]), name)
            self.assertEqual("Artifact" in doc["tools"], name == "design", name)
            self.assertEqual(doc["compact_window"], {"haiku": 133000, "*": 256000}, name)
            self.assertNotIn("context_window", doc, name)
            self.assertEqual(doc["role"], name + ".md")
            self.assertIn(name, doc["plugins"])
            for p in doc["plugins"]:
                self.assertIn(p, names, name)
            with open(os.path.join(folder, doc["role"]), encoding="utf-8") as fh:
                self.assertTrue(plan.body(fh.read()).startswith("You are "), name)
            # the role's agent of its plugin, as content/build writes it (tests/test_build.py)
            path = os.path.join(names[name], "agents", name + ".md")
            with open(path, encoding="utf-8", newline="") as fh:
                self.assertEqual(fh.read(), BUILT[os.path.realpath(path)], name)
            self.assertNotIn("subagents", doc, "%s: no agent of the kit has another as a subagent" % name)
            self.assertFalse({"model", "effort"} & set(doc), "%s: the model is chosen by hand" % name)
        with open(os.path.join(folder, "spec.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["plugins"], ["spec", "openspec", "dev"])
        self.assertIsNone(config.defaults()["session"]["agent"])

    def test_a_role_s_plugin_depends_on_agent_kit_alone(self):
        """Claude Code does not load a plugin given without the one it depends on, and each session of the kit has
        agent-kit; a role's other plugins (spec and toolsmith name openspec and dev) are no dependency"""
        listed = json.loads(text("agent-kit", "built-agents.json"))
        self.assertEqual(listed, ["design:design", "dev:dev", "orchestrator:orchestrator", "qa:qa", "spec:spec", "toolsmith:toolsmith",
                                  "tutor:tutor"])
        roles = {a.split(":")[0] for a in listed}
        for name, path in plugins():
            m = load(os.path.join(path, ".claude-plugin", "plugin.json"))
            if name in roles:
                self.assertEqual(m["dependencies"], ["agent-kit"], name)
            else:
                self.assertNotIn("dependencies", m, name)

    def test_each_hook_s_script_is_there(self):
        for name, path in plugins():
            hooks = os.path.join(path, "hooks", "hooks.json")
            if not os.path.exists(hooks):
                continue
            for event, groups in load(hooks)["hooks"].items():
                for g in groups:
                    for h in g["hooks"]:
                        files = HOOK_FILE.findall(h["command"])
                        self.assertTrue(files, "%s %s: %s" % (name, event, h["command"]))
                        for f in files:
                            p = os.path.join(path, f)
                            self.assertTrue(os.path.isfile(p), "%s %s: %s is missing" % (name, event, f))
                            r = subprocess.run(["bash", "-n", p], capture_output=True, text=True)
                            self.assertEqual(r.returncode, 0, r.stderr)


def text(*path):
    with open(os.path.join(PLUGINS, *path), encoding="utf-8") as f:
        return f.read()


class TheHooks(unittest.TestCase):
    """the hooks' scripts run as Claude Code runs them: bash, the event's JSON on stdin, in the session's folder"""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.cwd = os.path.join(self.tmp, "project")
        os.mkdir(self.cwd)

    def hook(self, plugin, script, stdin, env=None):
        """(the exit code, the output) of the plugin's script on stdin"""
        r = subprocess.run(["bash", os.path.join(PLUGINS, plugin, "scripts", script)], input=stdin, cwd=self.cwd,
                           capture_output=True, encoding="utf-8", timeout=30, start_new_session=True,
                           env=dict({"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.tmp},
                                    **(env or {})))
        self.assertEqual(r.stderr, "")
        return r.returncode, r.stdout

    def test_the_hook_of_a_task_sends_back_a_stop_with_no_end_line(self):
        d = os.path.join(self.tmp, ".local", "share", "agent-kit", "tasks", "web")
        os.makedirs(d)
        with open(os.path.join(d, "1.md"), "w", encoding="utf-8") as f:
            f.write("---\nid: 1\nproject: web\nstate: given\nagent: dev\n---\n\n## Goal\n\nfix the menu\n\n## Result\n")
        stop = lambda said, **env: self.hook("agent-kit", "task-stop.sh", json.dumps({"last_assistant_message": said}), env)
        # a session of no task: nothing; a stop with no end line: Claude Code is told not to stop; the end line: let through
        self.assertEqual(stop("Shall I go on?"), (0, ""))
        rc, out = stop("Shall I go on?", AGENT_KIT_TASK="web/1")
        self.assertEqual((rc, json.loads(out)["decision"]), (0, "block"))
        self.assertIn("Task 1 is not ended", json.loads(out)["reason"])
        self.assertEqual(stop("Fixed.\n=== TASK 1 DONE ===", AGENT_KIT_TASK="web/1"), (0, ""))
        with open(os.path.join(d, "1.md"), encoding="utf-8") as f:
            self.assertIn("state: done", f.read())
        self.assertEqual(stop("x", AGENT_KIT_TASK="web/9"), (0, ""))

    def test_the_common_rules_say_how_a_task_ends(self):
        rules = text("agent-kit", "system-prompt.md")
        for words in ("A question (can it be done, how, why, what do you think) is not a task: answer it, and do no "
                      "work for it", "a message that does not answer your question is not a yes",
                      "the next task the user gave you",
                      "Whether to do a thing nobody asked for is not such a choice: it is the user's.",
                      "Work a task to its end.", "a pull request opened, a review passed are not the end",
                      "Do not stop to report or to ask whether to go on.",
                      "you work from the first to the last with no stop between them",
                      "A choice inside a task does not stop the work.", "say what you assumed, and go on",
                      "every test passes", "A test checks the code, it does not define it",
                      "Do not change, weaken, skip or delete a test to make it pass.",
                      "a test you think is wrong you report, with the reason, and leave as it is"):
            self.assertIn(words, rules)

    def test_the_session_gets_the_common_rules_and_its_own(self):
        rc, out = self.hook("agent-kit", "session-rules.sh", '{"hook_event_name":"SessionStart","source":"compact"}')
        rules = text("agent-kit", "system-prompt.md") + text("agent-kit", "agent.md")
        self.assertEqual((rc, out), (0, rules))
        role = os.path.join(ROOT, "content", "agents", "qa.md")
        rc, out = self.hook("agent-kit", "session-rules.sh", "{}", {"AGENT_KIT_ROLE": role})
        with open(role, encoding="utf-8") as f:
            self.assertEqual((rc, out), (0, rules + "\n" + plan.body(f.read()) + "\n"))
        self.assertTrue(out.endswith("refuses the tools that write.\n"))
        self.assertNotIn("description:", out)

    def test_the_conversation_of_a_session_of_the_kit_is_written(self):
        """past-sessions, decision 2: the session_id of each start, resume, /clear and compaction, the last one kept;
        nothing outside a session of the kit or on input that is not one; never a word, always exit 0"""
        group = [g for g in load(os.path.join(PLUGINS, "agent-kit", "hooks", "hooks.json"))["hooks"]["SessionStart"]
                 if "session-conversation.sh" in g["hooks"][0]["command"]]
        self.assertEqual([g.get("matcher") for g in group], ["startup|resume|clear|compact"])
        sessions = os.path.join(self.tmp, ".config", "agent-kit", "sessions")
        os.makedirs(sessions)
        with open(os.path.join(sessions, "ab12.json"), "w") as f:
            f.write("{}")
        mine = os.path.join(sessions, "ab12.conversation")

        def given(doc, sid="ab12"):
            stdin = doc if isinstance(doc, str) else json.dumps(dict({"hook_event_name": "SessionStart"}, **doc))
            self.assertEqual(self.hook("agent-kit", "session-conversation.sh", stdin,
                                       {"AGENT_KIT_SESSION": sid} if sid is not None else {}), (0, ""))
            if not os.path.exists(mine):
                return None
            with open(mine) as f:
                return f.read()

        one, two = "5ecec735-0000-4000-8000-000000000001", "5ecec735-0000-4000-8000-000000000002"
        self.assertIsNone(given({"session_id": one}, sid=None))          # no session of the kit
        self.assertIsNone(given({"session_id": one}, sid="cd34"))        # no config of that ID
        self.assertIsNone(given({"session_id": one}, sid="../x"))
        self.assertEqual(given({"session_id": one, "source": "startup"}), one + "\n")
        self.assertEqual(given({"session_id": two, "source": "clear"}), two + "\n")
        for bad in ({"session_id": "abc123"}, {"session_id": 1}, {}, "not json", "[1]", ""):
            self.assertEqual(given(bad), two + "\n")
        self.assertEqual(sorted(os.listdir(sessions)), ["ab12.conversation", "ab12.json"])
        os.chmod(sessions, 0o500)                                        # a folder it cannot write: still exit 0
        self.addCleanup(os.chmod, sessions, 0o700)
        self.assertEqual(given({"session_id": one}), two + "\n")

    def test_the_conversation_hook_with_no_python(self):
        """past-sessions: with no python3 on the PATH the hook writes nothing and exits 0, with no word"""
        sessions = os.path.join(self.tmp, ".config", "agent-kit", "sessions")
        os.makedirs(sessions)
        with open(os.path.join(sessions, "ab12.json"), "w") as f:
            f.write("{}")
        bin_ = os.path.join(self.tmp, "bin")
        os.makedirs(bin_)
        for tool in ("bash", "head", "mktemp", "mv", "rm"):
            os.symlink(shutil.which(tool), os.path.join(bin_, tool))
        r = subprocess.run(["bash", os.path.join(PLUGINS, "agent-kit", "scripts", "session-conversation.sh")],
                           input=json.dumps({"session_id": "5ecec735-0000-4000-8000-000000000001"}), cwd=self.cwd,
                           capture_output=True, encoding="utf-8", timeout=30,
                           env={"PATH": bin_, "HOME": self.tmp, "AGENT_KIT_SESSION": "ab12"})
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(os.listdir(sessions), ["ab12.json"])

    def test_the_hook_gives_nothing_in_a_session_of_the_kit(self):
        for v in ("1", "0"):
            self.assertEqual(self.hook("agent-kit", "session-rules.sh", "{}", {"AGENT_KIT_PROMPT": v}), (0, ""))
            self.assertEqual(self.hook("agent-kit", "session-rules.sh", '{"agent_type":"qa"}',
                                       {"AGENT_KIT_PROMPT": v}), (0, ""))

    def rules_of(self, stdin, listed=None, env=None):
        """the output of session-rules.sh of a copy of agent-kit whose built-agents.json is listed (text as it is,
        None for no file), on stdin"""
        copy = os.path.join(self.tmp, "agent-kit")
        shutil.rmtree(copy, ignore_errors=True)
        os.makedirs(os.path.join(copy, "scripts"))
        for part in ("system-prompt.md", "agent.md", "scripts/session-rules.sh"):
            shutil.copy(os.path.join(PLUGINS, "agent-kit", part), os.path.join(copy, part))
        if listed is not None:
            with open(os.path.join(copy, "built-agents.json"), "w", encoding="utf-8") as f:
                f.write(listed)
        r = subprocess.run(["bash", os.path.join(copy, "scripts", "session-rules.sh")], input=stdin, cwd=self.cwd,
                           capture_output=True, encoding="utf-8", timeout=30,
                           env=dict({"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.tmp},
                                    **(env or {})))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def test_a_session_of_a_built_agent_gets_nothing(self):
        """a plain claude started as a role's agent has the rules in the agent's prompt, at a start, a resume and
        after a compaction"""
        listed = text("agent-kit", "built-agents.json")
        role = os.path.join(ROOT, "content", "agents", "design.md")
        for source in ("startup", "resume", "compact"):
            stdin = json.dumps({"hook_event_name": "SessionStart", "source": source, "agent_type": "design:design"})
            self.assertEqual(self.hook("agent-kit", "session-rules.sh", stdin), (0, ""))
            self.assertEqual(self.rules_of(stdin, listed, {"AGENT_KIT_ROLE": role}), "")

    def test_any_other_session_gets_the_rules(self):
        rules = text("agent-kit", "system-prompt.md") + text("agent-kit", "agent.md")
        listed = text("agent-kit", "built-agents.json")
        for stdin in ('{"hook_event_name":"SessionStart","source":"startup"}',     # no agent
                      '{"agent_type":"design"}', '{"agent_type":"agent-kit:reviewer"}',   # another agent
                      '{"agent_type":["design:design"]}', '["design:design"]',
                      "", "not json", '{"agent_type":"design:design"'):          # an input that cannot be read
            self.assertEqual(self.rules_of(stdin, listed), rules, stdin)
        design = '{"agent_type":"design:design"}'
        for bad in (None, "", "not json", '{"design:design": 1}', '"design:design"', '["design:design", 1]',
                    '["design:design", "design:../x"]', '["design:design", "a:b:c"]', '["design:design", "x"]',
                    '["design:design" '):                     # the list: not there, not JSON, no list of names
            self.assertEqual(self.rules_of(design, bad), rules, bad)
        self.assertEqual(self.rules_of(design, '["design:design"]'), "")
        self.assertEqual(self.rules_of(design, "[]"), rules)

    def test_without_python_the_rules(self):
        """no python3 on the PATH: the hook cannot read the list, and gives the rules"""
        bin_ = os.path.join(self.tmp, "bin")
        os.mkdir(bin_)
        for tool in ("bash", "dirname", "readlink", "cat"):
            os.symlink(shutil.which(tool), os.path.join(bin_, tool))
        rules = text("agent-kit", "system-prompt.md") + text("agent-kit", "agent.md")
        out = self.rules_of('{"agent_type":"design:design"}', text("agent-kit", "built-agents.json"),
                            {"PATH": bin_})
        self.assertEqual(out, rules)

    def test_a_subagent_of_a_session_with_claude_code_s_prompt_gets_nothing(self):
        self.assertEqual(self.hook("agent-kit", "subagent-rules.sh", "{}", {"AGENT_KIT_PROMPT": "0"}), (0, ""))
        self.assertTrue(self.hook("agent-kit", "subagent-rules.sh", "{}", {"AGENT_KIT_PROMPT": "1"})[1])

    def test_the_cheap_subagent_has_its_model_and_its_window(self):
        """the small window is for the cheap model only: the universal subagent names neither"""
        def head(name):
            lines = text("agent-kit", "agents/%s.md" % name).split("---")[1].strip().split("\n")
            return dict(line.split(": ", 1) for line in lines)
        self.assertEqual((head("runner")["name"], head("runner")["model"], head("runner")["autoCompactWindow"]),
                         ("runner", "haiku", "140000"))
        self.assertGreaterEqual(int(head("runner")["autoCompactWindow"]), 100000)
        self.assertFalse({"model", "autoCompactWindow"} & set(head("subagent")))
        self.assertEqual((head("web")["tools"], head("web")["model"]), ("WebSearch, WebFetch", "haiku"))
        self.assertEqual((head("reviewer")["tools"], head("reviewer")["model"]), ("Bash, Read", "sonnet"))
        for name in ("web", "Explore", "runner", "reviewer"):   # the session is told of each
            self.assertIn("`%s`" % name, text("agent-kit", "agent.md"))
        self.assertIn("several subagents in one message", text("agent-kit", "agent.md"))
        self.assertIn("Change no file", text("agent-kit", "agents/reviewer.md"))

    def test_a_subagent_gets_the_common_rules_and_its_own(self):
        rc, out = self.hook("agent-kit", "subagent-rules.sh", '{"hook_event_name":"SubagentStart"}')
        self.assertEqual(rc, 0)
        rules = text("agent-kit", "system-prompt.md").strip() + "\n" + text("agent-kit", "subagent.md").strip()
        self.assertEqual(json.loads(out),
                         {"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": rules}})

    def test_a_subagent_gets_the_lines_of_the_session_s_plugins(self):
        """between the common rules and its own; a file that is gone is left out"""
        own = text("openspec", "system-prompt.md").strip()
        self.assertIn("openspec/", own)
        self.assertNotIn("openspec", text("agent-kit", "system-prompt.md") + text("agent-kit", "agent.md"))
        self.assertIn("review", text("openspec", "agent.md"))
        paths = os.path.join(dict(plugins())["openspec"], "system-prompt.md") + ":" + os.path.join(self.tmp, "gone.md")
        rc, out = self.hook("agent-kit", "subagent-rules.sh", "{}", {"AGENT_KIT_PLUGIN_PROMPTS": paths})
        rules = "\n".join([text("agent-kit", "system-prompt.md").strip(), own, text("agent-kit", "subagent.md").strip()])
        self.assertEqual((rc, json.loads(out)["hookSpecificOutput"]["additionalContext"]), (0, rules))

    def no_code(self, doc):
        """the decision of qa's hook on this input (a dict, or text as it is): "deny", or "" when it passes"""
        rc, out = self.hook("qa", "no-code.sh", doc if isinstance(doc, str) else json.dumps(doc))
        self.assertEqual(rc, 0)
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else ""

    def test_qa_changes_no_file_of_the_project(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(self.cwd, link)
        for name, tool in (("Write", {"file_path": os.path.join(self.cwd, "a.py")}),
                           ("Edit", {"file_path": "src/a.py"}),
                           ("NotebookEdit", {"notebook_path": os.path.join(self.cwd, "n.ipynb")})):
            self.assertEqual(self.no_code({"tool_name": name, "tool_input": tool, "cwd": self.cwd}), "deny", name)
        self.assertEqual(self.no_code({"tool_input": {"file_path": os.path.join(self.cwd, "a.py")}, "cwd": link}),
                         "deny", "the folder by a link")

    def test_qa_may_write_elsewhere(self):
        for path in (os.path.join(self.tmp, "scratch.py"), "../scratch.py"):
            self.assertEqual(self.no_code({"tool_input": {"file_path": path}, "cwd": self.cwd}), "", path)

    def only_plans(self, doc):
        """the decision of spec's hook on this input: "deny", or "" when it passes"""
        rc, out = self.hook("spec", "openspec-only.sh", doc if isinstance(doc, str) else json.dumps(doc))
        self.assertEqual(rc, 0)
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else ""

    def test_spec_writes_only_its_plans(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(self.cwd, link)
        for tool in ({"file_path": os.path.join(self.cwd, "openspec", "changes", "web", "design.md")},
                     {"file_path": "openspec/config.yaml"}, {"file_path": os.path.join(self.tmp, "note.md")},
                     {"file_path": "../note.md"}):
            self.assertEqual(self.only_plans({"tool_input": tool, "cwd": self.cwd}), "", tool)
        for tool, cwd in (({"file_path": "src/app.py"}, self.cwd), ({"file_path": "openspec-x/a.md"}, self.cwd),
                          ({"file_path": "openspec/../src/app.py"}, self.cwd),
                          ({"notebook_path": os.path.join(self.cwd, "n.ipynb")}, self.cwd),
                          ({"file_path": os.path.join(self.cwd, "README.md")}, link)):
            self.assertEqual(self.only_plans({"tool_input": tool, "cwd": cwd}), "deny", tool)
        for doc in ("", "not json", {"tool_input": {"file_path": 5}, "cwd": self.cwd}):
            self.assertEqual(self.only_plans(doc), "", doc)
        os.makedirs(os.path.join(self.cwd, "src"))
        os.symlink(os.path.join(self.tmp, "outside.txt"), os.path.join(self.cwd, "src", "out.txt"))
        os.makedirs(os.path.join(self.cwd, "openspec"))
        os.symlink(os.path.join(self.cwd, "src"), os.path.join(self.cwd, "openspec", "code"))
        for path in ("src/out.txt", "openspec/code/app.py"):
            self.assertEqual(self.only_plans({"tool_input": {"file_path": path}, "cwd": self.cwd}), "deny", path)

    def test_input_it_cannot_read_passes(self):
        for doc in ("", "not json", "[]", {}, {"tool_input": "x", "cwd": self.cwd},
                    {"tool_input": {"file_path": 5}, "cwd": self.cwd}, {"tool_input": {"file_path": "a.py"}}):
            self.assertEqual(self.no_code(doc), "", doc)


@unittest.skipUnless(all(shutil.which(t) for t in GATE_TOOLS), "a program the gate's tests link is missing")
class TheGate(unittest.TestCase):
    """the cases of the gate owner-run, in bash: a home folder of their own, a fake tailscale and ip; nothing leaves
    the machine"""
    def cases(self, name):
        r = subprocess.run(["bash", os.path.join(ROOT, "tests", name)], stdin=subprocess.DEVNULL,
                           capture_output=True, encoding="utf-8", timeout=120, start_new_session=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"passed [1-9][0-9]*, failed 0(, skipped [0-9]+)?\n$")

    def test_owner_run(self):
        self.cases("owner-run.test.sh")

    def test_the_hooks_of_the_gate(self):
        self.cases("owner-stop.test.sh")


INSTALLER = """echo "$OPENSPEC_VERSION" > "$OPENSPEC_INSTALL_DIR/asked"
printf '#!/bin/sh\\necho "telemetry=$OPENSPEC_TELEMETRY $*"\\n' > "$OPENSPEC_INSTALL_DIR/openspec"
chmod 755 "$OPENSPEC_INSTALL_DIR/openspec"
"""


class TheOpenSpecPlugin(unittest.TestCase):
    """bin/openspec with a made-up install script: nothing is downloaded"""
    BIN = os.path.join(PLUGINS, "openspec", "bin", "openspec")

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.home = self._t.name
        self.installer = os.path.join(self.home, "install.sh")
        with open(self.installer, "w", encoding="utf-8") as f:
            f.write(INSTALLER)

    def tearDown(self):
        self._t.cleanup()

    def run_it(self, *args):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home,
               "AGENT_KIT_OPENSPEC_URL": "file://" + self.installer}
        r = subprocess.run([self.BIN, *args], env=env, capture_output=True, encoding="utf-8", timeout=60)
        return r.returncode, r.stdout, r.stderr

    def version(self):
        with open(self.BIN, encoding="utf-8") as f:
            return re.search(r"^VERSION=(\S+)$", f.read(), re.M).group(1)

    @unittest.skipUnless(os.path.isdir(os.path.join(ROOT, ".claude", "skills")), "the version to install has no skills of the repository")
    def test_the_skills_are_those_of_the_repository(self):
        ours, theirs = os.path.join(PLUGINS, "openspec", "skills"), os.path.join(ROOT, ".claude", "skills")
        names = sorted(n for n in os.listdir(theirs) if n.startswith("openspec-"))
        self.assertEqual(sorted(os.listdir(ours)), names)
        for n in names:
            with open(os.path.join(ours, n, "SKILL.md"), "rb") as a:
                with open(os.path.join(theirs, n, "SKILL.md"), "rb") as b:
                    self.assertEqual(a.read(), b.read(), n)

    def test_the_first_call_installs_its_version_once(self):
        folder = os.path.join(self.home, ".local", "share", "agent-kit", "openspec", self.version())
        rc, out, err = self.run_it("list", "--json")
        self.assertEqual((rc, out), (0, "telemetry=0 list --json\n"))
        self.assertIn("downloading OpenSpec %s" % self.version(), err)
        with open(os.path.join(folder, "asked"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), self.version())
        self.assertEqual(sorted(os.listdir(folder)), ["asked", "openspec"])     # no file of the download is left
        os.remove(self.installer)                                               # a second call downloads nothing
        self.assertEqual(self.run_it("list"), (0, "telemetry=0 list\n", ""))

    def test_init_writes_no_file_of_claude_code(self):
        self.assertEqual(self.run_it("init", "proj")[1], "telemetry=0 init proj --tools none\n")
        self.assertEqual(self.run_it("init", "--tools", "claude", "proj")[1], "telemetry=0 init --tools claude proj\n")

    def test_a_download_that_fails(self):
        os.remove(self.installer)
        rc, out, err = self.run_it("list")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("is not installed (the download failed)", err)
        folder = os.path.join(self.home, ".local", "share", "agent-kit", "openspec", self.version())
        self.assertEqual(os.listdir(folder), [])


if __name__ == "__main__":
    unittest.main()
