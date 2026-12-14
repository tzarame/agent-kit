"""test_orchestrator.py - the role orchestrator (work-cards, W17 and W18): its description, its text, its plan and its
plugin. Each test has a home folder of its own; the start is a dry run.
    python3 -m unittest discover -s tests"""
import json, os

from kit import plan
from test_role_agents import CONTENT, kit_file
from test_sessions import Home


class TheOrchestrator(Home):
    def setUp(self):
        Home.setUp(self)
        self.web = self.folder("web")

    def dry(self):
        self.user({"version": 4, "projects": {"web": {"folder": self.web}}})
        self.assertEqual(self.start("web", "--agent", "orchestrator", "--dry-run"), 0, self.io.err.getvalue())
        return json.loads(self.io.out.getvalue())

    def test_the_description_is_spec_s_with_its_own_role_plugin_and_no_subagent_model(self):
        spec, mine = (json.loads(kit_file("agents", n + ".json")) for n in ("spec", "orchestrator"))
        self.assertEqual(mine["role"], "orchestrator.md")
        self.assertEqual(mine["plugin_agent"], "orchestrator:orchestrator")
        self.assertEqual(mine["plugins"], ["orchestrator", "openspec"])
        self.assertNotIn("subagent_model", mine)
        rest = lambda d: {k: v for k, v in d.items() if k not in ("role", "plugin_agent", "plugins", "subagent_model")}
        self.assertEqual(rest(mine), rest(spec))

    def test_the_text_names_the_role_and_its_rules(self):
        text = kit_file("agents", "orchestrator.md")
        head, body = text.split("---\n", 2)[1:]
        self.assertIn("name: orchestrator\n", head)
        self.assertEqual(len([l for l in head.splitlines() if l.startswith("description:")]), 1)
        self.assertTrue(body.strip().startswith("You are the orchestrator."))
        for piece in ("Name the model in every call of a subagent.", "`cards/run N --review`",
                      "A subagent never runs above sonnet.", "Do not stop to report."):
            self.assertIn(piece, body)

    def test_the_plan_has_no_subagent_model_and_the_three_plugins(self):
        doc = self.dry()
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", doc["env"])
        self.assertIn("CLAUDE_CODE_SUBAGENT_MODEL", doc["unset"])
        dirs = [os.path.basename(doc["argv"][i + 1]) for i, a in enumerate(doc["argv"]) if a == "--plugin-dir"]
        self.assertEqual(dirs, [plan.CORE, "orchestrator", "openspec"])

    def test_the_plugin_has_no_hook_that_refuses_a_write(self):
        folder = os.path.join(CONTENT, "plugins", "orchestrator")
        self.assertFalse(os.path.exists(os.path.join(folder, "hooks")))
        self.assertTrue(os.path.exists(os.path.join(folder, "agents", "orchestrator.md")))
