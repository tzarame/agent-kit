"""test_repo_rules_mend3.py - the mends of the third review of the whole (openspec/changes/repo-rules, the work-cards
W17) on the command content/plugins/agent-kit/bin/repo-rules: a git that hangs before the read is not waited for, a
rule whose list is empty gives no line, and a CODEOWNERS entry gives no second line for a path written another way or
when a reviewer is asked for any change. The fake gh and the made-up repository are taken from test_repo_rules.
    python3 -m unittest discover -s tests -p 'test_repo_rules*.py'"""
import os, sys, unittest

import test_repo_rules as rules_test
from test_repo_rules import FILES, RULES, checks, pull_request, rule

Base = rules_test.Reading.__bases__[0]


class TheMendsThree(Base):
    def slow_git(self, word):
        """A git that sleeps 30 seconds when WORD is among its arguments; the other calls go to the real git."""
        real = os.readlink(os.path.join(self.bin, "git"))
        os.remove(os.path.join(self.bin, "git"))
        with open(os.path.join(self.bin, "git"), "w") as f:
            f.write("#!%s -I\nimport os, sys, time\nif %r in sys.argv:\n    time.sleep(30)\n"
                    "os.execv(%r, [%r] + sys.argv[1:])\n" % (sys.executable, word, real, real))
        os.chmod(os.path.join(self.bin, "git"), 0o755)

    def test_a_git_that_hangs_on_the_remote_is_not_waited_for(self):
        self.slow_git("remote")
        self.limit = "1"
        out = self.page("--fresh")
        self.assertLess(self.elapsed, 6, out)
        self.assertNotIn("Traceback", out)

    def test_a_git_that_hangs_on_the_first_question_is_not_waited_for(self):
        self.slow_git("--is-inside-work-tree")
        self.limit = "1"
        out = self.page("--fresh")
        self.assertLess(self.elapsed, 6, out)
        self.assertNotIn("Traceback", out)

    def test_a_rule_with_an_empty_list_gives_no_line(self):
        self.answer(RULES, [pull_request(1), checks("debian"),
                            rule("required_deployments", {"required_deployment_environments": []}),
                            rule("file_path_restriction", {"restricted_file_paths": []}),
                            rule("file_extension_restriction", {"restricted_file_extensions": []}),
                            rule("workflows", {"workflows": []}),
                            rule("code_scanning", {"code_scanning_tools": []})])
        out = self.page("--fresh")
        self.assertEqual([x for x in out.splitlines() if x.endswith(": .")], [], out)
        for words in ("deploy", "paths are refused", "extensions", "workflows must run", "Code scanning"):
            self.assertEqual(self.count_with(out, words), 0, out)
        self.assertNotIn("()", out)
        self.line_with(out, "debian")

    def test_a_rule_with_a_list_still_gives_its_line(self):
        self.answer(RULES, [pull_request(1), rule("file_path_restriction", {"restricted_file_paths": ["secrets/**"]})])
        self.line_with(self.page("--fresh"), "secrets/**")

    def test_one_path_written_two_ways_is_one_line(self):
        files = dict(FILES)
        files[".github/CODEOWNERS"] = "/docs/ @acme/ops\n"
        self.repo(files)
        self.answer(RULES, [pull_request(1, code_owners=True, reviewers=[
            {"minimum_approvals": 1, "file_patterns": ["docs/"], "reviewer": {"id": 7, "type": "Team"}}])])
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "docs/"), 1, out)

    def test_a_reviewer_of_any_change_leaves_no_line_to_codeowners(self):
        self.answer(RULES, [pull_request(1, code_owners=True, reviewers=[
            {"minimum_approvals": 1, "file_patterns": [], "reviewer": {"id": 9, "type": "User"}}])])
        out = self.page("--fresh")
        self.line_with(out, "any change needs 1 approval")
        self.assertEqual(self.count_with(out, "Changes under"), 0, out)


if __name__ == "__main__":
    unittest.main()
