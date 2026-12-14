"""test_repo_rules_tags.py - the rules on tags of the command repo-rules (openspec/changes/repo-rules, G2, G3, G5):
a ruleset on tags gives its line, a ruleset on branches gives none, a refusal of the rulesets is one line, every
call is a read, and the page stays at 25 lines. The fake gh and the made-up repository are those of
test_repo_rules.py (its class Base).
    python3 -m unittest discover -s tests"""
import unittest

import test_repo_rules as rules_test
from test_repo_rules import ALWAYS_BYPASS, API, FORBIDDEN, lines, rule

# test_repo_rules deletes its class Base from its names (it is not a test of its own): Base is the base of Reading
Base = rules_test.Reading.__bases__[0]

RULESETS = API + "/rulesets"
TAG_RULESET = RULESETS + "/5"
BRANCH_RULESET = RULESETS + "/6"


def ruleset(id_, target, *rules, enforcement="active"):
    """A ruleset as rulesets/ID gives it: its target and its rules."""
    return {"id": id_, "name": "ruleset %d" % id_, "target": target, "enforcement": enforcement,
            "rules": list(rules)}


class Tags(Base):
    """Task 1.2: the rules on tags, read from the rulesets of the repository and its organisation."""

    def test_a_rule_on_tags_that_restricts_creation_gives_its_line(self):
        self.answer(RULESETS, [{"id": 5, "target": "tag", "enforcement": "active"}])
        self.answer(TAG_RULESET, ruleset(5, "tag", rule("creation")))
        out = self.page("--fresh")
        self.line_with(out, "new tag is restricted")
        self.assertEqual(self.data("--fresh")["not_read"], [])
        self.assertTrue(any(p == TAG_RULESET for p in self.paths()), self.paths())

    def test_a_ruleset_on_branches_gives_no_line_on_tags(self):
        self.answer(RULESETS, [{"id": 6, "target": "branch", "enforcement": "active"}])
        self.answer(BRANCH_RULESET, ruleset(6, "branch", rule("creation")))   # never read: no tag in it
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "tag"), 0, out)
        self.assertNotIn(BRANCH_RULESET, self.paths())
        self.assertEqual(self.data("--fresh")["tag_rules"], [])

    def test_no_ruleset_at_all_gives_no_line_and_is_not_a_refusal(self):
        out = self.page("--fresh")   # the rulesets answer 404: none
        self.assertEqual(self.count_with(out, "tag"), 0, out)
        d = self.data("--fresh")
        self.assertEqual(d["tag_rules"], [])
        self.assertEqual(d["not_read"], [])

    def test_a_disabled_ruleset_on_tags_gives_no_line(self):
        self.answer(RULESETS, [{"id": 5, "target": "tag", "enforcement": "disabled"}])
        self.answer(TAG_RULESET, ruleset(5, "tag", rule("creation"), enforcement="disabled"))
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "tag"), 0, out)

    def test_a_403_on_the_rulesets_gives_the_other_parts_and_one_line(self):
        self.answer(RULESETS, FORBIDDEN, 403)
        out = self.page("--fresh")
        self.line_with(out, "only by a pull request")
        self.line_with(out, "must pass")
        self.assertEqual(self.count_with(out, "rules on tags could not be read"), 1, out)
        d = self.data("--fresh")
        self.assertEqual(d["not_read"], ["tags"])
        self.assertIsNone(d["tag_rules"])
        self.assertEqual(d["repo"], "acme/widgets")

    def test_a_403_on_one_ruleset_on_tags_is_one_line(self):
        self.answer(RULESETS, [{"id": 5, "target": "tag", "enforcement": "active"},
                               {"id": 7, "target": "tag", "enforcement": "active"}])
        self.answer(TAG_RULESET, FORBIDDEN, 403)
        self.answer(RULESETS + "/7", FORBIDDEN, 403)
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "rules on tags could not be read"), 1, out)
        d = self.data("--fresh")
        self.assertEqual(d["not_read"], ["tags"])
        self.assertIsNone(d["tag_rules"])

    def test_every_call_is_a_read_and_the_rulesets_are_among_them(self):
        self.answer(RULESETS, [{"id": 5, "target": "tag", "enforcement": "active"}])
        self.answer(TAG_RULESET, ruleset(5, "tag", rule("deletion")))
        self.data("--fresh")   # run_cmd checks that each call is a GET of api, with no field
        self.assertIn(RULESETS, self.paths())
        self.assertIn(TAG_RULESET, self.paths())

    def test_the_page_stays_at_25_lines(self):
        many = [ruleset(i, "tag", *[rule(t) for t in ("creation", "deletion", "update", "non_fast_forward")])
                for i in range(1, 8)]
        self.answer(RULESETS, [{"id": i, "target": "tag", "enforcement": "active"} for i in range(1, 8)])
        for i in range(1, 8):
            self.answer(RULESETS + "/%d" % i, many[i - 1])
        out = self.page("--fresh")
        self.assertLessEqual(len(lines(out)), 25, out)
        self.assertIn(ALWAYS_BYPASS, lines(out)[-2], out)
        self.assertIn("workflow", lines(out)[-1], out)


if __name__ == "__main__":
    unittest.main()
