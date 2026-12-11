"""test_panel_actions.py - the panel's list of actions (control-panel, decision 8; the spec panel, "Every command
has its place on the screen"): the list of centre/actions.py holds each command of kit/cli.py once and each word of
`kit task` once, each route it names is a route of the centre, and the page asks it.
    python3 -m unittest discover -s tests"""
import importlib.util, json, os, re, subprocess, sys, unittest

from kit import cli, tasks
from kit.io import ROOT

CENTRE = os.path.join(ROOT, "centre")
# the commands that may wait for their place: those of the day the list was made, less those that got it since
# (attach: the chat, task 4.3; autostart, task 4.14). A new command gets its place
MAY_WAIT = {"mcp", "update"}
NAMES = {"HOST": "h1", "MACHINE": "m1", "ID": "ab12", "PROJECT": "web", "TASK": "7"}


def load():
    spec = importlib.util.spec_from_file_location("panel_actions", os.path.join(CENTRE, "actions.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def routes():
    """the centre's routes, [[method, pattern]]: read in a process of its own, since the centre's modules are plain
    files that import each other by name"""
    out = subprocess.run([sys.executable, "-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import http_api; "
                          "print(json.dumps([[m, p] for m, p, _ in http_api.ROUTES]))", CENTRE],
                         capture_output=True, text=True, check=True, cwd=ROOT).stdout
    return json.loads(out)


def route_of(method, path, all_routes):
    """the patterns of the centre's routes that take the path, its names put in"""
    for word, name in NAMES.items():
        path = path.replace(word, name)
    return [p for m, p in all_routes if m == method and re.fullmatch(p, path)]


class ThePanelsActions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = load()
        cls.routes = routes()
        with open(os.path.join(CENTRE, "page.html"), encoding="utf-8") as f:
            cls.page = f.read()

    def test_each_command_of_the_kit_is_on_the_list_once(self):
        a = self.a
        lists = (a.ON_SCREEN, a.NOT_YET, a.NOT_AN_ACTION)
        self.assertEqual(a.unlisted(cli.COMMANDS, *lists), ([], []))
        self.assertEqual(sum(len(x) for x in lists), len(cli.COMMANDS))   # none on two lists

    def test_a_new_command_without_its_screen_is_named(self):
        a = self.a
        self.assertEqual(a.unlisted(list(cli.COMMANDS) + ["foo"], a.ON_SCREEN, a.NOT_YET, a.NOT_AN_ACTION),
                         (["foo"], []))
        self.assertEqual(a.unlisted(["start"], {"start": 1, "gone": 1}), ([], ["gone"]))

    def test_no_other_command_waits_for_its_place(self):
        self.assertEqual(sorted(set(self.a.NOT_YET) - MAY_WAIT), [])
        for name, why in list(self.a.NOT_YET.items()) + list(self.a.NOT_AN_ACTION.items()):
            self.assertTrue(why.strip(), name)

    def test_the_commands_of_no_person_are_not_in_the_usage(self):
        usage = set(re.findall(r"^  kit ([a-z][a-z-]*)", cli.USAGE, re.M))
        self.assertEqual(sorted(set(self.a.NOT_AN_ACTION) & usage), ["centre", "dashboard"])   # the two pages
        self.assertEqual(sorted((set(self.a.ON_SCREEN) | set(self.a.NOT_YET)) - usage), [])

    def test_each_route_is_one_of_the_centre_and_the_page_asks_it(self):
        for command, places in self.a.ON_SCREEN.items():
            self.assertTrue(places, command)
            for method, path, asked in places:
                self.assertEqual(len(route_of(method, path, self.routes)), 1, "%s: %s %s" % (command, method, path))
                for words in asked:
                    self.assertTrue(words in self.page, "%s: the page has no %r, for %s %s" % (command, words, method, path))

    def test_each_word_of_kit_task_is_on_the_list_once(self):
        a = self.a
        words = set(re.findall(r"^  kit task ([a-z]+)", tasks.USAGE, re.M))
        self.assertEqual(a.unlisted(words, a.TASK_ON_SCREEN, a.TASK_NOT_YET), ([], []))
        self.assertEqual(len(a.TASK_ON_SCREEN) + len(a.TASK_NOT_YET), len(words))
        for word, (method, path, asked) in a.TASK_ON_SCREEN.items():
            self.assertEqual(len(route_of(method, path, self.routes)), 1, "task %s: %s %s" % (word, method, path))
            self.assertTrue(asked, word)
            for words in asked:
                self.assertTrue(words in self.page, "task %s: the page has no %r, for %s %s" % (word, words, method, path))
        self.assertEqual(len(route_of("POST", "/hosts/HOST/tasks/boxes", self.routes)), 1)
        self.assertEqual(a.TASK_NOT_YET, {})   # no word of `kit task` waits for its place
        # the same routes inside a machine of a host's Incus
        for word, (method, path, _) in a.TASK_ON_SCREEN.items():
            inside = path.replace("/hosts/HOST/tasks", "/incus/instances/MACHINE/tasks")
            self.assertEqual(len(route_of(method, inside, self.routes)), 1, "task %s in a machine: %s %s" % (word, method, inside))

    def test_a_sessions_actions_are_in_a_machine_of_an_incus_too(self):
        for word in ("kill", "restart", "chat", "say", "autostart"):
            for method, path, _ in self.a.ON_SCREEN[word]:
                inside = path.replace("/hosts/HOST/", "/incus/instances/MACHINE/")
                self.assertEqual(len(route_of(method, inside, self.routes)), 1, "%s in a machine: %s %s" % (word, method, inside))
        # the chat's next read names the conversation and the byte; nothing else is taken there
        self.assertEqual(len(route_of("GET", "/hosts/HOST/agents/ID/chat/5ecec735-0000:120", self.routes)), 1)
        self.assertEqual(route_of("GET", "/hosts/HOST/agents/ID/chat/a/b", self.routes), [])

    def test_a_route_the_centre_does_not_have_is_seen(self):
        self.assertEqual(route_of("POST", "/hosts/HOST/nothing", self.routes), [])
        self.assertEqual(route_of("PATCH", "/hosts/HOST/agents", self.routes), [])


if __name__ == "__main__":
    unittest.main()
