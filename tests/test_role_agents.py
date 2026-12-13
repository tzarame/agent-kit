"""test_role_agents.py - the scenarios of the spec role-agents (split-agents-orchestrator) that a start shows: the
deny of a role's agent as a subagent, the plugins' folders of a role's session, the start by the role's agent and the
road of texts, and the dry run's line. Each test has a home folder of its own, with the kit's content and the
machine's own folder; the start is a dry run or a start with fake processes.
    python3 -m unittest discover -s tests"""
import io as textio, json, os, shutil
from unittest import mock

from kit import plan
from kit.engines import claude
from kit.io import ROOT
from test_sessions import Home, plan_flag

CONTENT = os.path.join(ROOT, "content")


def kit_file(*path):
    with open(os.path.join(CONTENT, *path), encoding="utf-8", newline="") as f:
        return f.read()


def off(role):
    """the deny rules of the description's own subagents_off"""
    return ["Agent(%s)" % n for n in json.loads(kit_file("agents", role + ".json"))["subagents_off"]]


def dirs(argv):
    return [argv[i + 1] for i, a in enumerate(argv) if a == "--plugin-dir"]


class Roles(Home):
    def setUp(self):
        Home.setUp(self)
        self.web = self.folder("web")

    def dry(self, *args, config=None, project=None, code=0):
        """the session's document of a dry run of `kit start web ARGS` with this config"""
        doc = dict({"version": 4, "projects": {"web": dict({"folder": self.web}, **(project or {}))}}, **(config or {}))
        self.user(doc)
        self.io.out, self.io.err, self.io.ids = textio.StringIO(), textio.StringIO(), ["ab12"]
        self.assertEqual(self.start("web", *args, "--dry-run"), code, self.io.err.getvalue())
        return json.loads(self.io.out.getvalue()) if code == 0 else None

    def deny(self, doc):
        s = plan_flag(doc["argv"], "--settings")
        return (json.loads(s).get("permissions") or {}).get("deny", []) if s else []

    def own_plugin(self, name, manifest=None, files=None, like=None):
        """a plugin of the machine's own folder: a copy of the kit's plugin like, or a new one, with its plugin.json
        (a text as it is, or the name) and files {path: text}"""
        folder = os.path.join(self.io.own, "plugins", name)
        if like:
            shutil.copytree(os.path.join(CONTENT, "plugins", like), folder)
        manifest = json.dumps({"name": name}) if manifest is None else manifest
        if manifest is not False:
            self.put(os.path.join(folder, ".claude-plugin", "plugin.json"), manifest)
        for path, text in (files or {}).items():
            os.makedirs(os.path.dirname(os.path.join(folder, path)), exist_ok=True)
            with open(os.path.join(folder, path), "w", encoding="utf-8", newline="") as f:
                f.write(text)
        return folder

    def own_agent(self, name, doc, role=None):
        self.put(os.path.join(self.io.own, "agents", name + ".json"), json.dumps(doc))
        if role is not None:
            self.put(os.path.join(self.io.own, "agents", name + ".md"), role)


class TheDeny(Roles):
    """A role's agent is the session, never its subagent"""
    def test_a_session_whose_plugins_hold_another_role(self):
        self.assertEqual(self.deny(self.dry("--agent", "toolsmith")),
                         off("toolsmith") + ["Agent(toolsmith:toolsmith)", "Agent(dev:dev)"])

    def test_the_plugin_of_a_subagent(self):
        self.assertEqual(self.deny(self.dry("--agent", "design", project={"subagents": ["qa"]})),
                         off("design") + ["Agent(design:design)", "Agent(qa:qa)"])

    def test_a_role_s_agent_the_machine_denies_already(self):
        doc = self.dry("--agent", "toolsmith", config={"agents": {"toolsmith": {"subagents_off": ["Plan", "dev:dev"]}}})
        self.assertEqual(self.deny(doc), ["Agent(Plan)", "Agent(dev:dev)", "Agent(toolsmith:toolsmith)"])
        # an entry of subagents_off doubled stays as it is
        doc = self.dry("--agent", "toolsmith", config={"agents": {"toolsmith": {"subagents_off": ["Plan", "Plan"]}}})
        self.assertEqual(self.deny(doc), ["Agent(Plan)", "Agent(Plan)", "Agent(toolsmith:toolsmith)",
                                          "Agent(dev:dev)"])

    def test_a_machine_s_own_plugin_under_a_role_s_name_with_a_subagent_of_that_name(self):
        built = kit_file("plugins", "design", "agents", "design.md")
        self.own_plugin("design", like="design",
                        files={"agents/design.md": built.replace("\n---\n", "\ntools: Read\n---\n", 1)})
        doc = self.dry("--agent", "design")
        self.assertNotIn("Agent(design:design)", self.deny(doc))
        self.assertIn("--system-prompt", doc["argv"])

    def test_a_role_s_plugin_known_by_another_name(self):
        self.own_plugin("dev", manifest=json.dumps({"name": "my-dev"}),
                        files={"agents/dev.md": kit_file("plugins", "dev", "agents", "dev.md")})
        deny = self.deny(self.dry("--agent", "toolsmith"))
        self.assertNotIn("Agent(dev:dev)", deny)
        self.assertIn("Agent(toolsmith:toolsmith)", deny)

    def test_a_list_with_an_entry_that_is_no_agent_s_name(self):
        self.own_plugin("agent-kit", like="agent-kit", files={"built-agents.json": '["dev:dev", "x:../../y"]'})
        read = []
        real = self.io.read_as_is
        for config, more in ((on("toolsmith", None), []), (None, ["Agent(toolsmith:toolsmith)"])):
            read.clear()
            with mock.patch.object(self.io, "read_as_is", side_effect=lambda p: read.append(p) or real(p)):
                deny = self.deny(self.dry("--agent", "toolsmith", config=config))
            self.assertEqual(deny, off("toolsmith") + more)
            agents = os.path.join(CONTENT, "plugins", "toolsmith", "agents") + os.sep
            self.assertFalse([p for p in read if not p.endswith(claude.BUILT) and not p.startswith(agents)], read)

    def test_a_plugin_of_another_origin_with_an_agent_of_its_own_name(self):
        notes = kit_file("plugins", "design", "agents", "design.md").replace("name: design", "name: notes")
        self.own_plugin("notes", files={"agents/notes.md": notes})
        deny = self.deny(self.dry("--agent", "design", project={"plugins": ["notes"]}))
        self.assertIn("Agent(design:design)", deny)
        self.assertNotIn("Agent(notes:notes)", deny)

    def test_a_session_with_no_built_agent_among_its_plugins(self):
        self.own_agent("notes", {"role": "notes.md", "plugins": ["openspec"]}, "You keep notes.\n")
        doc = self.dry("--agent", "notes")
        self.assertNotIn("permissions", json.loads(plan_flag(doc["argv"], "--settings") or "{}"))

    def test_the_list_is_not_there(self):
        folder = self.own_plugin("agent-kit", like="agent-kit")
        os.remove(os.path.join(folder, claude.BUILT))
        deny = self.deny(self.dry("--agent", "toolsmith", config=on("toolsmith", None)))
        self.assertEqual(deny, off("toolsmith"))
        # of these rules, the one of the agent the session is started as
        doc = self.dry("--agent", "toolsmith")
        self.assertEqual(plan_flag(doc["argv"], "--agent"), "toolsmith:toolsmith")
        self.assertEqual(self.deny(doc), off("toolsmith") + ["Agent(toolsmith:toolsmith)"])

    def test_a_session_of_the_road_of_texts(self):
        """trader: the deny rules end with Agent(dev:dev), and the rest of its command line is that of before"""
        doc = self.dry("--agent", "trader")
        self.assertEqual(self.deny(doc), off("dev") + ["Agent(dev:dev)"])
        with mock.patch.object(claude, "built_list", return_value=[]):
            before = self.dry("--agent", "trader")
        self.assertEqual(self.deny(before), off("dev"))
        at = doc["argv"].index("--settings")
        self.assertEqual(doc["argv"][:at + 1] + doc["argv"][at + 2:], before["argv"][:at + 1] + before["argv"][at + 2:])
        self.assertEqual(doc["env"], before["env"])


class TheDependency(Roles):
    """A role's plugin depends on the kit's plugin alone"""
    def test_a_project_adds_a_role_s_plugin_alone(self):
        kit = os.path.join(CONTENT, "plugins")
        for args, project, order in ((("--agent", "design"), {"plugins": ["spec"]}, ["agent-kit", "spec", "design"]),
                                     (("--agent", "design", "--plugin", "spec"), None,
                                      ["agent-kit", "design", "spec"])):
            got = dirs(self.dry(*args, project=project)["argv"])
            self.assertEqual(got, [os.path.join(kit, n) for n in order])
            for d in got:
                with open(os.path.join(d, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
                    self.assertLessEqual(set(json.load(f).get("dependencies", [])), set(order), d)


def on(name, value="same", **more):
    """the machine's config that names plugin_agent (NAME:NAME by default) in agents.NAME, with more fields"""
    return {"agents": {name: dict({"plugin_agent": "%s:%s" % (name, name) if value == "same" else value}, **more)}}


RULES = kit_file("plugins", "agent-kit", "system-prompt.md")
CORE_LINES = kit_file("plugins", "agent-kit", "agent.md")
BUILT_DESIGN = kit_file("plugins", "design", "agents", "design.md")
HEAD_DESIGN = plan.HEADER.match(BUILT_DESIGN).group(0)


class TheStartByTheAgent(Roles):
    """The start names the agent whose body is what the start would join"""
    def agent(self, doc):
        return plan_flag(doc["argv"], "--agent")

    def test_the_designer_s_start(self):
        doc = self.dry("--agent", "design", config=on("design"))
        argv = doc["argv"]
        self.assertEqual(self.agent(doc), "design:design")
        self.assertEqual(plan_flag(argv, "--system-prompt-snapshot"), "off")
        for flag in ("--system-prompt", "--append-system-prompt", "--agents"):
            self.assertNotIn(flag, argv)
        self.assertNotIn("kit-session", json.dumps(argv))
        self.assertEqual(doc["env"][plan.PROMPT_VAR], "1")
        self.assertIn("Agent(design:design)", self.deny(doc))
        self.assertEqual(self.io.err.getvalue().count("plugin_agent"), 0)

    def test_where_the_flags_stand(self):
        """--system-prompt-snapshot off where --system-prompt and it stood, --agent design:design where --agent
        kit-session stood, the rest in its order"""
        doc = self.dry("--agent", "design", config=on("design"))
        before = self.dry("--agent", "design", config=on("design", None))
        b = before["argv"]
        sp, ag = b.index("--system-prompt"), b.index("--agent")
        self.assertEqual(b[sp + 2:sp + 4], ["--system-prompt-snapshot", "off"])
        self.assertEqual(b[ag + 1:ag + 3], ["kit-session", "--agents"])
        expected = b[:sp] + ["--system-prompt-snapshot", "off"] + b[sp + 4:ag]
        expected = [a for a in expected if a not in ("--append-system-prompt", plan_flag(b, "--append-system-prompt"))]
        expected += ["--agent", "design:design"] + b[ag + 4:]
        self.assertEqual(doc["argv"], expected)
        self.assertEqual(doc["env"], before["env"])

    def notes(self, head=None, body=None, kept=None, **desc):
        """a machine's own description notes with a system_prompt, its role and its plugin notes, whose agent file
        has the session's texts as its body (head: the header's lines after name and description)"""
        self.own_agent("notes", dict({"system_prompt": os.path.join(CONTENT, "plugins", "agent-kit",
                                                                    "system-prompt.md"),
                                      "role": "notes.md", "plugins": ["notes"], "plugin_agent": "notes:notes",
                                      "tools": ["Bash", "Read", "Agent"]}, **desc),
                       "---\nname: notes\n---\nYou keep notes.\n")
        text = "---\nname: notes\ndescription: Notes\n%s---\n\n" % "".join(l + "\n" for l in head or ())
        text += body if body is not None else plan.prompt(RULES, "You keep notes.", CORE_LINES)
        self.own_plugin("notes", files={"agents/notes.md": text})

    def test_a_session_that_keeps_no_tool_for_its_subagents(self):
        self.notes()
        doc = self.dry("--agent", "notes")
        self.assertEqual(self.agent(doc), "notes:notes")
        self.assertNotIn("--system-prompt", doc["argv"])
        self.assertEqual(self.deny(doc), ["Agent(notes:notes)"])    # the agent it is started as, not built

    def test_a_description_built_over_a_role_with_other_tools(self):
        self.own_agent("lean", {"agent": "dev", "tools": ["Bash", "Read", "Edit", "Write", "Skill", "Agent",
                                                          "ToolSearch", "SubscribePR"]})
        doc = self.dry("--agent", "lean", config=on("dev"))
        self.assertEqual(self.agent(doc), "dev:dev")
        self.assertEqual(plan_flag(doc["argv"], "--tools").split(",")[-2:], ["WebSearch", "WebFetch"])

    def test_dev_haiku_is_dev_on_haiku_with_its_window(self):
        dev, hk = self.dry("--agent", "dev", config=on("dev")), self.dry("--agent", "dev-haiku", config=on("dev"))
        self.assertEqual(plan_flag(hk["argv"], "--model"), "haiku")
        self.assertEqual(plan_flag(hk["argv"], "--autocompact"), "132000")
        for flag in ("--tools", "--agent", "--system-prompt"):
            self.assertEqual(plan_flag(hk["argv"], flag), plan_flag(dev["argv"], flag), flag)
        self.assertEqual(self.deny(hk), self.deny(dev))

    def test_a_plugin_with_lines_added_at_the_start(self):
        doc = self.dry("--agent", "design", "--plugin", "openspec", config=on("design"))
        self.assertEqual(self.agent(doc), "design:design")
        self.assertEqual(plan_flag(doc["argv"], "--append-system-prompt"),
                         plan.prompt(kit_file("plugins", "openspec", "system-prompt.md"),
                                     kit_file("plugins", "openspec", "agent.md")))
        self.assertEqual(doc["env"][plan.PLUGIN_PROMPTS_VAR],
                         os.path.join(CONTENT, "plugins", "openspec", "system-prompt.md"))

    def test_a_plugin_with_lines_that_a_project_adds_to_a_role_that_names_none(self):
        doc = self.dry("--agent", "design", config=on("design"), project={"plugins": ["openspec"]})
        self.assertEqual(self.agent(doc), "design:design")
        self.assertIn(kit_file("plugins", "openspec", "agent.md").strip(),
                      plan_flag(doc["argv"], "--append-system-prompt"))

    def test_a_plugin_the_description_names_is_added_again(self):
        doc = self.dry("--agent", "toolsmith", config=on("toolsmith"), project={"plugins": ["openspec"]})
        self.assertEqual(self.agent(doc), "toolsmith:toolsmith")
        self.assertNotIn("--append-system-prompt", doc["argv"])

    def test_a_session_with_subagents_of_its_own(self):
        doc = self.dry("--agent", "design", config=on("design"), project={"subagents": ["qa"]})
        before = self.dry("--agent", "design", config=on("design", None), project={"subagents": ["qa"]})
        self.assertEqual(self.agent(doc), "design:design")
        made = json.loads(plan_flag(before["argv"], "--agents"))
        del made["kit-session"]
        self.assertEqual(json.loads(plan_flag(doc["argv"], "--agents")), made)
        self.assertEqual(list(made), ["qa"])

    def test_a_subagent_s_plugin_brings_no_text(self):
        doc = self.dry("--agent", "design", config=on("design"), project={"subagents": ["spec"]})
        self.assertEqual(self.agent(doc), "design:design")
        self.assertNotIn("--append-system-prompt", doc["argv"])
        self.assertIn(os.path.join(CONTENT, "plugins", "openspec"), dirs(doc["argv"]))


class TheRoadOfTexts(Roles):
    """The road of texts stays, and the dry run says why the agent was not taken"""
    def road(self, *args, reason=None, line=None, **kw):
        """the document of a dry run started by the road of texts, and its line of plugin_agent"""
        doc = self.dry(*args, **kw)
        self.assertNotIn(plan_flag(doc["argv"], "--agent"), [a for a in json.loads(kit_file(
            "plugins", "agent-kit", "built-agents.json"))] + ["notes:notes"])
        lines = [l for l in self.io.err.getvalue().splitlines() if "plugin_agent" in l]
        if reason is not None:
            self.assertEqual(len(lines), 1, lines)
            self.assertTrue(lines[0].endswith(" is not taken: " + reason), lines)
        if line is not None:
            self.assertEqual(lines, [line])
        return doc

    def design(self, text=None, manifest=None, agent_md=True):
        """the machine's own plugin design: the kit's, with this agent file (None: the built one; False: none)"""
        folder = self.own_plugin("design", like="design", manifest=manifest)
        path = os.path.join(folder, "agents", "design.md")
        if text is False:
            os.remove(path)
        elif text is not None:
            with open(path, "w" if isinstance(text, str) else "wb", **({"encoding": "utf-8", "newline": ""}
                                                                        if isinstance(text, str) else {})) as f:
                f.write(text)
        return folder

    def test_a_role_built_over_another_with_its_own_text(self):
        doc = self.road("--agent", "trader", config=on("dev"),
                        line="kit start --dry-run: plugin_agent dev:dev is not taken: the agent's text is not the "
                             "session's")
        self.assertIn(plan.body(kit_file("agents", "trader.md")), plan_flag(doc["argv"], "--system-prompt"))

    def test_the_machine_sets_another_role_text(self):
        mine = self.put(os.path.join(self.home, "mine.md"), "You are mine.\n")
        doc = self.road("--agent", "dev", config=on("dev", role=mine),
                        line="kit start --dry-run: plugin_agent dev:dev is not taken: the agent's text is not the "
                             "session's")
        self.assertIn("You are mine.", plan_flag(doc["argv"], "--system-prompt"))

    def test_the_machine_sets_other_tools_for_the_subagents(self):
        doc = self.road("--agent", "dev", config=on("dev", subagent_tools=["WebSearch"]),
                        reason="the agent's tools are not the session's")
        self.assertEqual(plan_flag(doc["argv"], "--agent"), "kit-session")
        self.assertEqual(json.loads(plan_flag(doc["argv"], "--agents"))["kit-session"]["disallowedTools"],
                         ["WebSearch"])

    def test_the_session_s_own_tools_hold_a_kept_tool(self):
        tools = json.loads(kit_file("agents", "dev.json"))["tools"] + ["WebSearch"]
        doc = self.road("--agent", "dev", config=on("dev", tools=tools),
                        reason="the agent's tools are not the session's")
        self.assertEqual(json.loads(plan_flag(doc["argv"], "--agents"))["kit-session"]["disallowedTools"],
                         ["WebFetch"])

    def test_two_conditions_that_do_not_hold(self):
        mine = self.put(os.path.join(self.home, "mine.md"), "You are mine.\n")
        self.road("--agent", "dev", config=on("dev", role=mine, subagent_tools=["WebSearch"]),
                  reason="the agent's text is not the session's")

    def same_as_before(self, *args, config=None, **kw):
        """the dry run of a session the rule gives no agent is that of plugin_agent null"""
        doc = self.road(*args, config=config, **kw)
        role = args[args.index("--agent") + 1]
        cfg = json.loads(json.dumps(config or {}))
        cfg.setdefault("agents", {}).setdefault(role, {})["plugin_agent"] = None
        before = self.dry(*args, config=cfg, **{k: v for k, v in kw.items() if k == "project"})
        self.assertEqual((doc["argv"], doc["env"]), (before["argv"], before["env"]))
        return doc

    def test_a_text_added_before_the_session_s_own_lines(self):
        self.put(os.path.join(self.home, "more.md"), "More.\n")
        doc = self.same_as_before("--agent", "design", config=on("design"),
                                  project={"system_prompt_append": "~/more.md"},
                                  reason="the agent's text is not the session's")
        self.assertTrue(plan_flag(doc["argv"], "--append-system-prompt").startswith("More.\n\n"))

    def test_a_project_s_plugin_with_lines_before_the_description_s(self):
        self.own_plugin("notes", files={"system-prompt.md": "The notes' rules.\n", "agent.md": "Notes.\n"})
        doc = self.same_as_before("--agent", "toolsmith", config=on("toolsmith"), project={"plugins": ["notes"]},
                                  reason="the agent's text is not the session's")
        self.assertIn("The notes' rules.", plan_flag(doc["argv"], "--append-system-prompt"))

    def test_a_machine_s_own_plugin_under_the_kit_s_name(self):
        self.own_plugin("agent-kit", like="agent-kit", files={"agent.md": "The machine's own words.\n"})
        doc = self.road("--agent", "design", config=on("design"), reason="the agent's text is not the session's")
        self.assertEqual(plan_flag(doc["argv"], "--append-system-prompt"), "The machine's own words.\n")

    def test_a_built_file_that_is_stale(self):
        copy = os.path.join(self.home, "work", "content")
        shutil.copytree(CONTENT, copy)
        with open(os.path.join(copy, "agents", "design.md"), "a", encoding="utf-8") as f:
            f.write("\nA changed line.\n")
        doc = self.road("--agent", "design", config=dict(on("design"), content={"dir": "~/work/content"}),
                        reason="the agent's text is not the session's")
        self.assertIn("A changed line.", plan_flag(doc["argv"], "--system-prompt"))
        self.assertIn(os.path.join(copy, "plugins", "design"), dirs(doc["argv"]))

    def test_a_machine_s_own_plugin_with_no_agent_file(self):
        self.design(False)
        self.road("--agent", "design", config=on("design"), reason="the plugin design has no agent design")

    def test_an_agent_that_is_not_there(self):
        self.road("--agent", "design", config=on("design", "design:nope"),
                  line="kit start --dry-run: plugin_agent design:nope is not taken: the plugin design has no agent "
                       "nope")

    def test_a_plugin_the_session_is_not_given(self):
        self.road("--agent", "design", config=on("design", "dev:dev"), reason="the session is not given the plugin dev")

    def test_a_body_that_ends_inside_a_text(self):
        role = plan.body(kit_file("agents", "design.md"))
        self.design(HEAD_DESIGN + "\n" + plan.prompt(RULES, role[:len(role) // 2]))
        doc = self.road("--agent", "design", config=on("design"), reason="the agent's text is not the session's")
        self.assertEqual(plan_flag(doc["argv"], "--system-prompt").count(role), 1)

    def test_a_header_not_in_the_build_s_form(self):
        body = BUILT_DESIGN[len(HEAD_DESIGN):]
        lines = HEAD_DESIGN.split("\n")              # ---, name, description, disallowedTools, ---, ""
        desc = lines[2][len("description: "):]
        for head in (lines[:4] + ["tools: Read"] + lines[4:], lines[:4] + ["model: haiku"] + lines[4:],
                     [lines[0], "name: designer"] + lines[2:],
                     lines[:2] + ['description: "%s"' % desc] + lines[3:],
                     lines[:2] + ["description: The role: design"] + lines[3:],
                     lines[:2] + ["description: The rôle design"] + lines[3:],
                     lines[:2] + ["description: true"] + lines[3:], lines[:2] + ["description: True"] + lines[3:],
                     [lines[0], lines[2], lines[1]] + lines[3:],
                     lines[:3] + ["disallowedTools: WebSearch, WebSearch, WebFetch"] + lines[4:],
                     lines[:3] + ["disallowedTools: WebSearch,WebFetch"] + lines[4:],
                     lines[:3] + ["disallowedTools: WebSearch, WebFetch "] + lines[4:],
                     ["---", "name: design", "description: %s" % desc, "disallowedTools: WebSearch, WebFetch"]):
            with self.subTest(head=head):
                shutil.rmtree(os.path.join(self.io.own, "plugins"), ignore_errors=True)
                self.design("\n".join(head) + body)
                self.road("--agent", "design", config=on("design"),
                          reason="the agent's file is not in the build's form")
        shutil.rmtree(os.path.join(self.io.own, "plugins"))
        self.design(BUILT_DESIGN.replace("\n", "\r\n"))
        self.road("--agent", "design", config=on("design"), reason="the agent's file is not in the build's form")

    def test_a_body_with_carriage_returns(self):
        self.design(HEAD_DESIGN + BUILT_DESIGN[len(HEAD_DESIGN):].replace("\n", "\r\n"))
        self.road("--agent", "design", config=on("design"), reason="the agent's text is not the session's")

    def test_no_line_of_tools_in_a_session_that_keeps_some(self):
        self.design(HEAD_DESIGN.replace("disallowedTools: WebSearch, WebFetch\n", "") +
                    BUILT_DESIGN[len(HEAD_DESIGN):])
        self.road("--agent", "design", config=on("design"), reason="the agent's tools are not the session's")

    def test_a_line_of_tools_in_a_session_that_keeps_none(self):
        TheStartByTheAgent.notes(self, head=["disallowedTools: WebSearch"])
        self.road("--agent", "notes", reason="the agent's tools are not the session's")

    def test_an_agent_s_file_that_cannot_be_read(self):
        for text in (b"\xff\xfe not UTF-8", "folder"):
            with self.subTest(text=text):
                shutil.rmtree(os.path.join(self.io.own, "plugins"), ignore_errors=True)
                folder = self.design(text if isinstance(text, bytes) else False)
                if text == "folder":
                    os.makedirs(os.path.join(folder, "agents", "design.md"))
                self.road("--agent", "design", config=on("design"), reason="the plugin design has no agent design")

    def test_a_plugin_known_by_another_name(self):
        self.design(manifest=json.dumps({"name": "my-design"}))
        self.road("--agent", "design", config=on("design"),
                  reason="the plugin.json of design does not name it design")

    def test_a_plugin_json_that_cannot_be_read(self):
        for manifest in ('{"name": "des\xffign"}'.encode("latin-1"), "not json", '{"name": "design", "name": "design"}',
                         '{"description": "no name"}', '{"name": ["design"]}', '["design"]'):
            with self.subTest(manifest=manifest):
                shutil.rmtree(os.path.join(self.io.own, "plugins"), ignore_errors=True)
                folder = self.design(manifest="{}")
                with open(os.path.join(folder, ".claude-plugin", "plugin.json"), "wb") as f:
                    f.write(manifest if isinstance(manifest, bytes) else manifest.encode("utf-8"))
                self.road("--agent", "design", config=on("design"),
                          reason="the plugin.json of design does not name it design")

    def test_a_folder_of_the_machine_s_own_that_is_no_plugin(self):
        for kind in ("none", "folder"):
            with self.subTest(kind=kind):
                shutil.rmtree(os.path.join(self.io.own, "plugins"), ignore_errors=True)
                folder = os.path.join(self.io.own, "plugins", "design")
                os.makedirs(os.path.join(folder, "agents"))
                with open(os.path.join(folder, "agents", "design.md"), "w", encoding="utf-8") as f:
                    f.write("not the form")
                if kind == "folder":
                    os.makedirs(os.path.join(folder, ".claude-plugin", "plugin.json"))
                doc = self.dry("--agent", "design", config=on("design"))
                self.assertEqual(plan_flag(doc["argv"], "--agent"), "design:design")
                self.assertIn(os.path.join(CONTENT, "plugins", "design"), dirs(doc["argv"]))

    def test_a_session_with_claude_code_s_prompt(self):
        """no system_prompt: Claude Code's own prompt, and the role's text after it"""
        self.own_agent("notes", {"role": "notes.md", "plugins": ["notes"], "plugin_agent": "notes:notes"},
                       "---\nname: notes\n---\nYou keep notes.\n")
        self.own_plugin("notes", files={"agents/notes.md": "---\nname: notes\ndescription: Notes\n---\n\n"
                                                           "You keep notes.\n"})
        doc = self.road("--agent", "notes", line="kit start --dry-run: plugin_agent notes:notes is not taken: the "
                                                 "session has no system_prompt")
        self.assertNotIn("--system-prompt", doc["argv"])
        self.assertEqual(plan_flag(doc["argv"], "--append-system-prompt"), "You keep notes.\n")
        self.assertEqual(doc["env"][plan.PROMPT_VAR], "0")

    def test_a_value_that_is_no_agent_s_name(self):
        for value in ("design", "design:../x", "design:a:b", "design:", ":design", "désign:design",
                      "design:design\n", " design:design"):
            with self.subTest(value=value):
                read = []
                with mock.patch.object(self.io, "read_as_is", side_effect=lambda p: read.append(p)):
                    self.dry("--agent", "design", config=on("design", value), code=2)
                self.assertIn("plugin_agent", self.io.err.getvalue())
                self.assertEqual(read, [])

    def test_a_project_sets_the_field_for_a_machine_s_own_role(self):
        self.own_agent("notes", {"system_prompt": os.path.join(CONTENT, "plugins", "agent-kit", "system-prompt.md"),
                                 "role": "notes.md"}, "---\nname: notes\n---\nYou keep notes.\n")
        doc = self.road("--agent", "notes", project={"plugin_agent": "design:design"},
                        reason="the session is not given the plugin design")
        self.assertIn("You keep notes.", plan_flag(doc["argv"], "--system-prompt"))

    def test_back_to_the_road_of_texts(self):
        doc = self.dry("--agent", "design", config=on("design", None))
        self.assertEqual(plan_flag(doc["argv"], "--agent"), "kit-session")
        self.assertNotIn("plugin_agent", self.io.err.getvalue())

    def test_opencode(self):
        self.dry(project={"engine": "opencode", "model": "openai/gpt-5", "permission_mode": "manual",
                          "plugin_agent": "design:design"}, code=2)
        self.assertIn("engine: opencode does not have plugin_agent", self.io.err.getvalue())


class TheReason(Roles):
    """The dry run says why an agent was not taken, and nothing else keeps it"""
    def test_a_field_that_is_not_set(self):
        self.own_agent("plain", {"role": "plain.md"}, "You are plain.\n")
        self.dry("--agent", "plain")
        self.assertNotIn("plugin_agent", self.io.err.getvalue())

    def test_a_real_start_says_nothing_and_the_reason_is_not_kept(self):
        self.user({"version": 4, "projects": {"web": {"folder": self.web}}, **on("dev")})
        self.assertEqual(self.start("web", "--agent", "trader"), 0)
        self.assertNotIn("plugin_agent", self.io.err.getvalue())
        self.assertNotIn("is not taken", json.dumps(self.session()))
        doc = self.dry("--agent", "trader", config=on("dev"))
        self.assertIn("is not taken", self.io.err.getvalue())
        for words in ("is not taken", "the agent's text is not the session's"):
            self.assertNotIn(words, self.io.out.getvalue())
            self.assertNotIn(words, json.dumps(doc))
