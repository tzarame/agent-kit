"""test_build.py - content/build, the role agents of the content (split-agents-orchestrator, decision 3): which
descriptions are built, the header and the body of a built file, the list, the check of a stale file or list, a
build of another folder from another folder, a name the build's form cannot hold; and that each body is the texts the
road of texts gives the same description.
    python3 -m unittest discover -s tests"""
import io as textio, json, os, shutil, subprocess, sys, tempfile, unittest

from kit import plan
from kit.sessions import start
from test_plugins import build_module
from test_sessions import FakeIo, plan_flag

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "content", "build")
CONTENT = os.path.join(ROOT, "content")
ROLES = ("design", "dev", "orchestrator", "qa", "spec", "toolsmith", "tutor")


def read(*path):
    with open(os.path.join(*path), encoding="utf-8", newline="") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def snapshot(folder):
    """{path: bytes} of each file under folder"""
    out = {}
    for d, _, fs in os.walk(folder):
        for f in fs:
            with open(os.path.join(d, f), "rb") as fh:
                out[os.path.join(d, f)] = fh.read()
    return out


class TheBuild(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.home = os.path.join(self.tmp, "home")
        os.mkdir(self.home)
        self.copy = os.path.join(self.tmp, "copy")

    def make_copy(self):
        shutil.copytree(CONTENT, self.copy, symlinks=True)
        return self.copy

    def run_build(self, *args, cwd=None):
        """(the exit code, the output, the error output) of content/build run from another folder than the root"""
        r = subprocess.run([sys.executable, BUILD] + list(args), cwd=cwd or self.tmp, capture_output=True,
                           encoding="utf-8", timeout=60,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home})
        return r.returncode, r.stdout, r.stderr

    def test_the_check_passes_on_the_repository_s_content(self):
        self.assertEqual(self.run_build("--check"), (0, "", ""))

    def test_the_list_and_the_header_of_a_built_file(self):
        self.assertEqual(json.loads(read(CONTENT, "plugins", "agent-kit", "built-agents.json")),
                         ["design:design", "dev:dev", "orchestrator:orchestrator", "qa:qa", "spec:spec", "toolsmith:toolsmith", "tutor:tutor"])
        dev = read(CONTENT, "plugins", "dev", "agents", "dev.md")
        self.assertEqual(dev.split("\n")[:6], [
            "---", "name: dev", "description: The role dev of the kit, as a session; never start it as a subagent.",
            "disallowedTools: WebSearch, WebFetch", "---", ""])
        for role in ROLES:
            text = read(CONTENT, "plugins", role, "agents", role + ".md")
            self.assertNotIn("\r", text, role)
            head = plan.HEADER.match(text).group(0)
            self.assertTrue(head.isascii(), role)
            self.assertEqual(head.count("\n"), 5, role)

    def test_which_descriptions_are_built(self):
        """a description whose own file names a system_prompt and that has a plugin of its name; trader and dev-haiku
        are dev with other fields; a new one is built with no change of the build"""
        for name in ("trader", "dev-haiku"):
            self.assertFalse(os.path.exists(os.path.join(CONTENT, "plugins", name)), name)
        copy = self.make_copy()
        write(os.path.join(copy, "agents", "notes.json"),
              json.dumps({"system_prompt": "../plugins/agent-kit/system-prompt.md", "role": "notes.md",
                          "plugins": ["notes"]}))
        write(os.path.join(copy, "agents", "notes.md"), "---\nname: notes\n---\nYou keep notes.\n")
        write(os.path.join(copy, "plugins", "notes", ".claude-plugin", "plugin.json"), '{"name": "notes"}')
        rc, out, err = self.run_build("--check", "--content", copy)
        self.assertEqual(rc, 1)
        self.assertEqual(err.splitlines(), [
            "content/build --check: %s differs from a new build" % os.path.join(copy, "plugins", "notes", "agents",
                                                                               "notes.md"),
            "content/build --check: %s differs from a new build" % os.path.join(copy, "plugins", "agent-kit",
                                                                               "built-agents.json")])
        self.assertEqual(self.run_build("--content", copy)[0], 0)
        self.assertIn("notes:notes", json.loads(read(copy, "plugins", "agent-kit", "built-agents.json")))
        notes = read(copy, "plugins", "notes", "agents", "notes.md")
        self.assertTrue(notes.startswith("---\nname: notes\ndescription: The role notes of the kit, as a session; "
                                         "never start it as a subagent.\n---\n\n"))   # no tool kept: no line
        self.assertIn("You keep notes.", notes)
        self.assertEqual(self.run_build("--content", copy, "--check"), (0, "", ""))
        for name in ("trader", "dev-haiku"):
            self.assertFalse(os.path.exists(os.path.join(copy, "plugins", name)), name)
        self.assertNotIn("dev-haiku", read(copy, "plugins", "agent-kit", "built-agents.json"))

    def test_the_common_rules_changed_and_not_built(self):
        copy = self.make_copy()
        with open(os.path.join(copy, "plugins", "agent-kit", "system-prompt.md"), "a", encoding="utf-8") as f:
            f.write("\nA new rule.\n")
        before = snapshot(copy)
        rc, out, err = self.run_build("--check", "--content", copy)
        self.assertEqual((rc, out), (1, ""))
        self.assertEqual(sorted(err.splitlines()), sorted(
            "content/build --check: %s differs from a new build" % os.path.join(copy, "plugins", r, "agents", r + ".md")
            for r in ROLES))
        self.assertEqual(snapshot(copy), before)                # the check writes nothing
        rc, out, err = self.run_build("--content", copy)
        self.assertEqual((rc, len(out.splitlines()), err), (0, 7, ""))
        self.assertIn("A new rule.", read(copy, "plugins", "dev", "agents", "dev.md"))

    def test_the_list_not_built_again(self):
        copy = self.make_copy()
        listed = os.path.join(copy, "plugins", "agent-kit", "built-agents.json")
        write(listed, json.dumps([a for a in json.loads(read(listed)) if a != "dev:dev"], indent=2) + "\n")
        self.assertEqual(self.run_build("--check", "--content", copy),
                         (1, "", "content/build --check: %s differs from a new build\n" % listed))

    def test_a_build_of_another_folder_reads_that_folder_alone(self):
        """from another folder, in a home with a config, agents and plugins of its own, and a content.dir: none read"""
        own = os.path.join(self.home, ".config", "agent-kit")
        other = os.path.join(self.tmp, "other")
        write(os.path.join(own, "config.json"), json.dumps({
            "version": 4, "content": {"dir": other}, "session": {"subagent_tools": ["WebSearch"]},
            "agents": {"dev": {"role": os.path.join(own, "agents", "mine.md"), "subagent_tools": ["Bash"]}}}))
        write(os.path.join(own, "agents", "mine.md"), "You are mine.\n")
        write(os.path.join(own, "agents", "dev.json"), json.dumps({"role": "mine.md"}))
        write(os.path.join(own, "plugins", "agent-kit", ".claude-plugin", "plugin.json"), '{"name": "agent-kit"}')
        write(os.path.join(own, "plugins", "agent-kit", "agent.md"), "The machine's own words.\n")
        write(os.path.join(other, "agents", "dev.json"), json.dumps({"role": "../x.md"}))
        copy = self.make_copy()
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.mkdir(elsewhere)
        self.assertEqual(self.run_build("--check", "--content", copy, cwd=elsewhere), (0, "", ""))
        os.remove(os.path.join(copy, "plugins", "dev", "agents", "dev.md"))
        self.assertEqual(self.run_build("--content", copy, cwd=elsewhere)[0], 0)
        self.assertEqual(snapshot(copy)[os.path.join(copy, "plugins", "dev", "agents", "dev.md")],
                         read(CONTENT, "plugins", "dev", "agents", "dev.md").encode("utf-8"))

    def test_a_name_the_form_cannot_hold(self):
        """the build stops, names it and changes no file, though the other files are stale"""
        cases = []
        for tool in ("mcp.x", "a:b", "a/b"):
            cases.append(("dev.json", "subagent_tools", ["WebSearch", tool], tool))
        for role in ("on", "Yes", "2dev", "a.b"):
            cases.append((role, None, None, role))
        for case, field, value, named in cases:
            with self.subTest(named=named):
                shutil.rmtree(self.copy, ignore_errors=True)
                copy = self.make_copy()
                with open(os.path.join(copy, "plugins", "agent-kit", "system-prompt.md"), "a", encoding="utf-8") as f:
                    f.write("\nA new rule.\n")
                if field:
                    path = os.path.join(copy, "agents", case)
                    doc = json.loads(read(path))
                    doc[field] = value
                    write(path, json.dumps(doc))
                else:
                    write(os.path.join(copy, "agents", case + ".json"),
                          json.dumps({"system_prompt": "../plugins/agent-kit/system-prompt.md"}))
                    write(os.path.join(copy, "plugins", case, ".claude-plugin", "plugin.json"),
                          json.dumps({"name": case}))
                before = snapshot(copy)
                rc, out, err = self.run_build("--content", copy)
                self.assertEqual((rc, out), (2, ""))
                self.assertIn(": %s: the build's form cannot hold this name" % named, err)
                self.assertEqual(snapshot(copy), before)

    def test_a_role_whose_description_names_a_plugin_with_lines(self):
        """toolsmith: the common rules, the role's text, the session's own lines of agent-kit, the lines of
        openspec, in that order"""
        body = plan.body(read(CONTENT, "plugins", "toolsmith", "agents", "toolsmith.md"))
        parts = [read(CONTENT, "plugins", "agent-kit", "system-prompt.md"),
                 plan.body(read(CONTENT, "agents", "toolsmith.md")),
                 read(CONTENT, "plugins", "agent-kit", "agent.md"),
                 read(CONTENT, "plugins", "openspec", "system-prompt.md"),
                 read(CONTENT, "plugins", "openspec", "agent.md")]
        self.assertEqual(body, plan.prompt(*parts).strip())
        self.assertNotIn("openspec/", plan.body(read(CONTENT, "plugins", "dev", "agents", "dev.md"))
                         .split(read(CONTENT, "plugins", "agent-kit", "agent.md").strip())[1])

    def test_the_build_as_a_module_gives_the_files(self):
        out = build_module().build(CONTENT)
        self.assertEqual(sorted(os.path.relpath(p, os.path.realpath(CONTENT)) for p in out), sorted(
            ["plugins/agent-kit/built-agents.json"] + ["plugins/%s/agents/%s.md" % (r, r) for r in ROLES]))


class TheRoadOfTexts(unittest.TestCase):
    """the body of each built file is the texts of --system-prompt and --append-system-prompt the road of texts gives
    the same description, in that order (task 2.2)"""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = os.path.realpath(t.name)
        os.makedirs(os.path.join(self.home, "web"))

    def road(self, role):
        io = FakeIo(self.home)
        io.out, io.err = textio.StringIO(), textio.StringIO()
        self.assertEqual(start.start(io, ["web", "--agent", role, "--dry-run"]), 0, io.err.getvalue())
        argv = json.loads(io.out.getvalue())["argv"]
        return plan_flag(argv, "--system-prompt"), plan_flag(argv, "--append-system-prompt")

    def test_each_body_is_the_road_s_texts(self):
        os.makedirs(os.path.join(self.home, ".config", "agent-kit"))
        with open(os.path.join(self.home, ".config", "agent-kit", "config.json"), "w", encoding="utf-8") as f:
            # the road of texts: the machine turns the roles' agents off
            json.dump({"version": 4, "projects": {"web": {"folder": os.path.join(self.home, "web")}},
                       "agents": {role: {"plugin_agent": None} for role in ROLES}}, f)
        for role in ROLES:
            system, appended = self.road(role)
            self.assertIsNotNone(system, role)
            joined = system.strip() + ("\n\n" + appended.strip() if appended else "")
            self.assertEqual(plan.body(read(CONTENT, "plugins", role, "agents", role + ".md")), joined, role)


if __name__ == "__main__":
    unittest.main()
