"""test_repo_rules_default.py - the lines of the page that differ from the kit's default way of work are marked
(content/plugins/agent-kit/bin/repo-rules, openspec/changes/repo-rules, design G8, the requirement "The repository's
configuration is above the kit's default"). The fake gh and the made-up repository are test_repo_rules.Base's.
    python3 -m unittest discover -s tests"""
import unittest

import test_repo_rules as rules_test
from test_repo_rules import API, RULES, REPO, checks, lines, pull_request, rule

# test_repo_rules deletes its class Base from its names (it is not a test of its own): Base is the base of Reading
Base = rules_test.Reading.__bases__[0]
DIFFERS = " (differs from the kit's default)"   # the ending of a marked line, as the card words it


class TheMergeMethods(Base):
    """The merge methods that differ from the kit's default: the one way, and no merge commit."""

    def test_only_squash_is_marked(self):
        self.answer(API, dict(REPO, allow_merge_commit=False, allow_squash_merge=True, allow_rebase_merge=False))
        out = self.page("--fresh")
        line = self.line_with(out, "Merge by squash: it is the only way this repository allows.")
        self.assertTrue(line.endswith(DIFFERS), line)
        self.assertNotIn("Merge methods allowed", out)

    def test_only_rebase_is_marked(self):
        self.answer(API, dict(REPO, allow_merge_commit=False, allow_squash_merge=False, allow_rebase_merge=True))
        out = self.page("--fresh")
        line = self.line_with(out, "Merge by rebase: it is the only way this repository allows.")
        self.assertTrue(line.endswith(DIFFERS), line)
        self.assertNotIn("Merge methods allowed", out)

    def test_no_merge_commit_but_squash_and_rebase_is_marked(self):
        self.answer(API, dict(REPO, allow_merge_commit=False, allow_squash_merge=True, allow_rebase_merge=True))
        out = self.page("--fresh")
        line = self.line_with(out, "A merge commit is not allowed: merge by squash or rebase.")
        self.assertTrue(line.endswith(DIFFERS), line)
        self.assertNotIn("Merge methods allowed", out)


class TheRules(Base):
    """The rules that differ from the kit's default: signatures, a linear history, a push, a force."""

    def test_required_signatures_is_marked(self):
        self.answer(RULES, [pull_request(1), rule("required_signatures")])
        out = self.page("--fresh")
        line = self.line_with(out, "Every commit must be signed.")
        self.assertTrue(line.endswith(DIFFERS), line)

    def test_required_linear_history_is_marked(self):
        self.answer(RULES, [pull_request(1), rule("required_linear_history")])
        out = self.page("--fresh")
        line = self.line_with(out, "linear history")
        self.assertTrue(line.endswith(DIFFERS), line)

    def test_a_push_allowed_with_no_pull_request_rule_is_marked(self):
        self.answer(RULES, [checks("debian")])   # the token may push (REPO), no rule asks for a pull request
        out = self.page("--fresh")
        line = self.line_with(out, "A push to main is allowed here", "kit still works by a branch")
        self.assertTrue(line.endswith(DIFFERS), line)
        self.assertEqual(self.count_with(out, "A push to main is allowed here"), 1, out)

    def test_no_push_line_when_a_pull_request_rule_exists_or_no_push_right(self):
        self.answer(RULES, [pull_request(1)])
        self.assertEqual(self.count_with(self.page("--fresh"), "A push to main"), 0)
        self.answer(RULES, [checks("debian")])
        self.answer(API, dict(REPO, permissions={"admin": False, "maintain": False, "push": False,
                                                 "triage": True, "pull": True}))
        self.assertEqual(self.count_with(self.page("--fresh"), "A push to main"), 0)

    def test_no_rule_forbids_a_push_by_force_is_said_not_marked(self):
        self.answer(RULES, [pull_request(1), rule("deletion")])
        out = self.page("--fresh")
        line = self.line_with(out, "No rule forbids a push by force here")
        self.assertIn("do not push by force without the owner's word.", line)
        self.assertFalse(line.endswith(DIFFERS), line)

    def test_a_rule_forbidding_a_force_push_gives_no_such_line(self):
        self.answer(RULES, [pull_request(1), rule("non_fast_forward")])
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "No rule forbids a push by force"), 0, out)
        self.line_with(out, "Nobody may force-push to the branch.")

    def test_no_rule_for_deletion_gives_no_line(self):
        self.answer(RULES, [pull_request(1), rule("non_fast_forward")])
        out = self.page("--fresh")
        for x in lines(out):
            self.assertNotIn("delet", x.lower(), out)


class TheKitsDefault(Base):
    """A repository like the kit's default has no marked line, and the page is 25 lines at most."""

    def test_a_repository_like_the_kits_default_has_no_marked_line(self):
        self.answer(API, dict(REPO, allow_merge_commit=True, allow_squash_merge=True, allow_rebase_merge=False))
        self.answer(RULES, [pull_request(1), rule("non_fast_forward"), rule("deletion")])
        out = self.page("--fresh")
        marked = [x for x in lines(out) if x.endswith(DIFFERS)]
        self.assertEqual(marked, [], out)
        self.line_with(out, "Merge methods allowed: merge commit, squash.")
        self.line_with(out, "only by a pull request")

    def test_the_page_with_every_marked_line_is_25_lines_at_most(self):
        self.answer(API, dict(REPO, allow_merge_commit=False, allow_squash_merge=True, allow_rebase_merge=False))
        self.answer(RULES, [rule("required_signatures"), rule("required_linear_history"),
                            rule("quantum_lock"), rule("tachyon_gate")] + [rule("deletion")] * 30)
        out = self.page("--fresh")
        self.assertLessEqual(len(lines(out)), 25, out)
        self.assertIn(DIFFERS, out)


if __name__ == "__main__":
    unittest.main()
