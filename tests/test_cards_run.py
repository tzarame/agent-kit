"""cards/run: what it reads of a card and of a worker's stream (work-cards, W14). No worker is started here."""
import importlib.machinery, importlib.util, json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
loader = importlib.machinery.SourceFileLoader("cards_run", os.path.join(ROOT, "cards", "run"))
run = importlib.util.module_from_spec(importlib.util.spec_from_loader("cards_run", loader))
loader.exec_module(run)
sys.path.insert(0, ROOT)
from kit import config                              # noqa: E402

BODY = """## Goal

A thing.

## Lands in

<!-- The group's branch `group/NAME`, or "its own pull request". -->

%s

## Blocked by

nothing
"""


class TheCard(unittest.TestCase):
    def test_a_part_is_read_without_the_template_s_comment(self):
        self.assertEqual(run.part(BODY % "`group/mcp-files`", "Lands in"), "`group/mcp-files`")
        self.assertEqual(run.part(BODY % "x", "Goal"), "A thing.")
        self.assertEqual(run.part(BODY % "x", "Frame"), "")

    def test_the_branch_a_card_lands_in(self):
        self.assertEqual(run.lands_in(BODY % "`group/mcp-files`"), "group/mcp-files")
        self.assertEqual(run.lands_in(BODY % "its own pull request"), "main")
        self.assertEqual(run.lands_in("## Goal\n\nno such part\n"), "main")
        # the template's own comment names group/NAME: it is not the card's answer
        self.assertEqual(run.lands_in(BODY % ""), "main")
        # a body edited on GitHub's page has the lines of Windows
        self.assertEqual(run.lands_in((BODY % "`group/mcp-files`").replace("\n", "\r\n")), "group/mcp-files")
        self.assertEqual(run.part((BODY % "x").replace("\n", "\r\n"), "Goal"), "A thing.")

    def test_a_lands_in_that_is_neither_is_not_guessed(self):
        for text in ("the branch of the page", "group/Upper", "`group/a` or `group/b`", "main"):
            with self.assertRaises(run.Stop, msg=text):
                run.lands_in(BODY % text)

    def test_the_branch_s_words(self):
        self.assertEqual(run.words("[kit-rust 1.1] The recorded outputs of the Python kit's --dry-run"),
                         "the-recorded-outputs-of-the")
        self.assertEqual(run.words("[x] ???"), "card")

    def test_the_role_and_the_model_by_the_labels(self):
        self.assertEqual(run.choose(["card:fill", "model:haiku"], False), ("worker-dev", "haiku"))
        self.assertEqual(run.choose(["card:work", "model:sonnet", "worker:worker-docs"], False),
                         ("worker-docs", "sonnet"))
        # a card `card:cut` starts no worker, for a try or for a review: the orchestrator cuts it (W18)
        for review in (False, True):
            with self.assertRaises(run.Stop):
                run.choose(["card:cut", "model:opus"], review)
        self.assertEqual(run.choose(["card:work", "model:opus"], True), ("worker-review", "haiku"))
        # the first review is on Haiku whatever the card's model, so it needs no model's label
        self.assertEqual(run.choose(["card:fill"], True), ("worker-review", "haiku"))

    def test_a_card_with_no_model_or_two_is_refused(self):
        for labels in (["card:work"], ["model:haiku", "model:opus"], ["model:gpt"],
                       ["model:haiku", "worker:worker-a", "worker:worker-b"], ["model:haiku", "worker:../x"],
                       # a label starts only a role of the workers' family
                       ["model:haiku", "worker:system"], ["model:haiku", "worker:dev"]):
            with self.assertRaises(run.Stop, msg=labels):
                run.choose(labels, False)
        with self.assertRaises(run.Stop):
            run.choose(["card:cut", "model:opus"], True)      # a cut is not reviewed by the first review

    def test_the_first_message_holds_the_page_the_card_and_its_comments(self):
        card = {"title": "T", "body": "the body", "labels": ["card:work"],
                "comments": [{"at": "2026-12-13", "body": "a later word"}]}
        text = run.message("o/r", 7, card, "card/7-t", "group/g", "the page", "worker-dev")
        for piece in ("issue #7 of the repository o/r", "card/7-t, made from group/g", "the page", "the body",
                      "a later word"):
            self.assertIn(piece, text)
        self.assertNotIn("You review", text)
        self.assertNotIn("An earlier try", text)

    def test_the_review_is_told_the_page_is_the_worker_s(self):
        card = {"title": "T", "body": "b", "labels": [], "comments": []}
        text = run.message("o/r", 7, card, "card/7-t", "group/g", "the page", "worker-review", " M a.py")
        self.assertIn("git diff origin/group/g...HEAD", text)
        self.assertIn("you change no file", text)
        self.assertIn("the page", text)
        self.assertNotIn("An earlier try", text)

    def test_a_second_try_is_told_what_the_first_left(self):
        card = {"title": "T", "body": "b", "labels": [], "comments": []}
        text = run.message("o/r", 7, card, "card/7-t", "main", "p", "worker-dev", " M a.py")
        self.assertIn("An earlier try worked here", text)
        self.assertIn(" M a.py", text)

    def test_a_base_made_before_the_page_gets_this_checkout_s_one(self):
        class Shown:
            def __init__(self, code, out=""):
                self.returncode, self.stdout = code, out
        self.assertEqual(run.the_page(Shown(0, "the base's page")), "the base's page")
        with tempfile.TemporaryDirectory() as d:
            own = os.path.join(d, "cards.md")
            self.assertIn("no docs/cards.md", run.the_page(Shown(128), own))
            with open(own, "w", encoding="utf-8") as f:
                f.write("this checkout's page")
            self.assertEqual(run.the_page(Shown(128), own), "this checkout's page")
            self.assertEqual(run.the_page(Shown(0, "the base's page"), own), "the base's page")

    def test_a_cut_card_is_refused_with_one_line(self):
        with self.assertRaises(run.Stop) as cm:
            run.choose(["card:cut", "model:opus"], False)
        self.assertIn("orchestrator cuts", str(cm.exception))
        self.assertNotIn("\n", str(cm.exception))


class TheCount(unittest.TestCase):
    def test_the_numbers_of_a_stream(self):
        lines = [{"type": "system", "subtype": "init"},
                 {"type": "assistant", "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 900,
                                                            "cache_creation_input_tokens": 90}}},
                 {"type": "system", "subtype": "compact_boundary"},
                 {"type": "assistant", "message": {"usage": {"input_tokens": 5}}},
                 {"type": "result", "num_turns": 4, "duration_ms": 61499, "total_cost_usd": 0.5, "is_error": False,
                  "session_id": "s", "usage": {"input_tokens": 1, "cache_read_input_tokens": 2,
                                               "cache_creation_input_tokens": 3, "output_tokens": 7}}]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            with open(p, "w") as f:
                f.write("not json\n[1]\n" + "\n".join(json.dumps(x) for x in lines) + "\n")
            c = run.count(p)
        self.assertEqual((c["compactions"], c["peak_context"], c["turns"], c["seconds"], c["cost_usd"]),
                         (1, 1000, 4, 61, 0.5))
        self.assertEqual((c["input_tokens_all_turns"], c["output_tokens"], c["session"]), (6, 7, "s"))

    def test_a_stream_with_no_result(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            open(p, "w").close()
            self.assertEqual(run.count(p), {"compactions": 0, "peak_context": 0})


class TheKeys(unittest.TestCase):
    def test_a_wrong_call_is_refused_before_anything_is_read(self):
        for args in ([], ["x"], ["1", "2"], ["1", "--repo", "o/r"], ["\u00b2"], ["1" * 10]):
            p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "cards", "run")] + args, text=True,
                               capture_output=True)
            self.assertEqual(p.returncode, 2, args)
            self.assertIn("cards/run:", p.stderr)


class TheRoles(unittest.TestCase):
    """the workers' profiles: W14"""
    def test_each_worker_compacts_at_100k_and_asks_nothing(self):
        for name, tools in (("worker-dev", ["Bash", "Read", "Edit", "Write"]), ("worker-review", ["Bash", "Read"])):
            with open(os.path.join(ROOT, "content", "agents", name + ".json")) as f:
                d = json.load(f)
            self.assertEqual(d["compact_window"], 133000, name)
            self.assertEqual(d["permission_mode"], "bypassPermissions", name)
            self.assertEqual(d["tools"], tools, name)
            self.assertFalse(d["remote_control"] or d["project_config"] or d["bundled_skills"], name)
            # no MCP server of the machine and no skill of claude.ai in a worker's window
            self.assertTrue(d["mcp_strict"], name)
            self.assertFalse(d["claude_ai_connectors"] or d["claude_ai_plugins"] or d["claude_ai_skills"], name)
            self.assertFalse(d["idle_compact"], name)
            # all share one text, each adds its own; the files are there and the fields are the config's own
            self.assertEqual((d["system_prompt"], d["role"]), ("worker.md", name + ".md"), name)
            for f in ("worker.md", name + ".md"):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, "content", "agents", f)), f)
            config.agent_fields(dict(d, role="/" + d["role"], system_prompt="/" + d["system_prompt"]), name)

    def test_the_command_of_a_worker_has_no_text_for_a_person(self):
        argv, env, unset = run.the_plan(7, "worker-dev", "haiku")
        self.assertNotIn("--append-system-prompt", argv)
        self.assertEqual(argv[argv.index("--model") + 1], "haiku")
        self.assertEqual(argv[argv.index("--autocompact") + 1], "133000")
        self.assertEqual(argv[argv.index("--tools") + 1], "Bash,Read,Edit,Write")
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(argv[-4:], ["--print", "--output-format", "stream-json", "--verbose"])
        self.assertIn("You are a worker", argv[argv.index("--system-prompt") + 1])

    def test_the_caller_s_session_is_not_handed_on(self):
        env = run.clean({"PATH": "/bin", "TMUX": "x", "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli",
                         "AGENT_KIT_SESSION": "abcd", "AGENT_KIT_TASK": "1", "HOME": "/h",
                         "AGENT_KIT_MACHINE": "the owner's"})
        # the machine's name stays: a worker ends what it writes on GitHub with it
        self.assertEqual(env, {"PATH": "/bin", "HOME": "/h", "AGENT_KIT_MACHINE": "the owner's"})

    def test_the_first_review_changes_no_file(self):
        with open(os.path.join(ROOT, "content", "agents", "worker-review.json")) as f:
            tools = json.load(f)["tools"]
        self.assertNotIn("Edit", tools)
        self.assertNotIn("Write", tools)


if __name__ == "__main__":
    unittest.main()
