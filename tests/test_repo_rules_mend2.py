"""test_repo_rules_mend2.py - the mends of the second review of the whole (card #408, openspec/changes/repo-rules, the
work-cards W17) on the command content/plugins/agent-kit/bin/repo-rules: one limit for the git calls too, the clone's
own facts never kept in the copy, one line for one path, no line for a CODEOWNERS entry with no owner nor for a check
list with no check, "any change" for a reviewer with no path, a copy that is not an object, and no dead code.
The fake gh, the made-up repository and its base are taken from test_repo_rules (imported, not copied).
    python3 -m unittest discover -s tests -p 'test_repo_rules*.py'"""
import json, os, sys, unittest

from kit.io import ROOT
import test_repo_rules as rules_test
from test_repo_rules import ALWAYS_BYPASS, FILES, RULES, checks, lines, pull_request
from test_repo_rules_mend import load_command

# test_repo_rules deletes its class Base from its names (it is not a test of its own): Base is the base of Reading
Base = rules_test.Reading.__bases__[0]


class TheMendsTwo(Base):
    """One test (or more) for each mend of the second review, each failing without its mend."""

    def test_a_git_that_hangs_is_not_waited_for(self):
        # mend 2: a fake git that sleeps 30 seconds for ls-tree (the other calls go to the real git) and a limit of
        # one second: the read ends in time, the files are named as not read, and one line says so
        real = os.readlink(os.path.join(self.bin, "git"))
        os.remove(os.path.join(self.bin, "git"))
        with open(os.path.join(self.bin, "git"), "w") as f:
            f.write("#!%s -I\nimport os, sys, time\nif 'ls-tree' in sys.argv:\n    time.sleep(30)\n"
                    "os.execv(%r, [%r] + sys.argv[1:])\n" % (sys.executable, real, real))
        os.chmod(os.path.join(self.bin, "git"), 0o755)
        self.limit = "1"
        out = self.page("--fresh")
        self.assertLess(self.elapsed, 6, out)
        self.assertIn("The files of the default branch were not read in time: repo-rules --fresh reads them.",
                      lines(out), out)
        self.assertEqual(self.count_with(out, "not read in time"), 1, out)
        self.assertEqual(self.data("--fresh")["not_read"], ["files"])

    def test_the_clone_s_own_facts_are_read_at_each_run_and_not_kept(self):
        # mend 3: the copy holds no hooks path nor signing key; the next run, from the copy and with no call of gh,
        # says the hooks path that the clone has now
        self.page("--fresh")
        with open(self.copy(), encoding="utf-8") as f:
            saved = json.load(f)
        self.assertNotIn("hooks_path", saved["git"])
        self.assertNotIn("signing_key", saved["git"])
        self.git("config", "core.hooksPath", ".githooks")
        out = self.page()
        self.assertEqual(self.calls(), [], "the copy is used: gh is not called")
        self.assertIn("This clone runs the hooks of .githooks on a commit and a push.", lines(out), out)

    def test_a_copy_from_an_older_version_is_not_trusted_for_the_clone_s_facts(self):
        # mend 3: a copy that holds a hooks path of its own time: the clone now has none, and the page says none
        self.page("--fresh")
        with open(self.copy(), encoding="utf-8") as f:
            saved = json.load(f)
        saved["git"]["hooks_path"] = ".stale-hooks"
        with open(self.copy(), "w", encoding="utf-8") as f:
            json.dump(saved, f)
        out = self.page()
        self.assertEqual(self.count_with(out, ".stale-hooks"), 0, out)

    def test_a_read_without_the_files_leaves_no_copy(self):
        # mend 3: origin/main deleted, so the files are not read: the read is not kept as the copy
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.page("--fresh")
        self.assertFalse(os.path.exists(self.copy()))

    def test_a_path_of_a_required_reviewer_gets_one_line(self):
        # mend 5: the reviewer's line for .github/** and the CODEOWNERS entry of .github/** are one line, the first
        self.answer(RULES, [pull_request(1, code_owners=True, reviewers=[
            {"minimum_approvals": 1, "file_patterns": [".github/**"], "reviewer": {"id": 7, "type": "Team"}}]),
            checks("debian")])
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, ".github/**"), 1, out)
        self.line_with(out, "a change under .github/** needs 1 approval from team 7")

    def test_a_codeowners_entry_with_no_owner_gives_no_line(self):
        # mend 6: in CODEOWNERS a path with no owner takes the requirement away: no line for docs/**
        files = dict(FILES)
        files[".github/CODEOWNERS"] = "docs/**\n.github/** @acme/ops\n"
        self.repo(files)
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "Changes under docs/**"), 0, out)
        self.line_with(out, "Changes under .github/**")

    def test_a_reviewer_with_no_path_is_any_change(self):
        # mend 7: a required reviewer with no file pattern is for any change, said so, not "a change under "
        self.answer(RULES, [pull_request(1, code_owners=True, reviewers=[
            {"minimum_approvals": 1, "file_patterns": [], "reviewer": {"id": 9, "type": "User"}}])])
        out = self.page("--fresh")
        self.line_with(out, "any change needs 1 approval from user 9")
        self.assertEqual(self.count_with(out, "a change under"), 0, out)

    def test_a_rule_of_required_checks_with_no_check_gives_no_line(self):
        # mend 7: a rule of required checks that names no check says nothing
        self.answer(RULES, [pull_request(1, code_owners=True), checks()])
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "must pass"), 0, out)
        self.assertNotIn("These checks must pass before a change merges: .", out)

    def test_the_docs_say_a_team_is_given_by_its_number(self):
        # mend 7: the limit is said in the docs, under Known limits
        with open(os.path.join(ROOT, "docs", "repo-rules.md"), encoding="utf-8") as f:
            self.assertIn("A team in a rule is given by its number: GitHub's answer has no name.", f.read())

    def test_a_copy_that_is_not_an_object_is_no_copy(self):
        # mend 8: a copy that is a list, or a text, is no copy: the page is printed and the command exits 0
        for text in ("[]", '"a text"'):
            os.makedirs(os.path.dirname(self.copy()), exist_ok=True)
            with open(self.copy(), "w", encoding="utf-8") as f:
                f.write(text)
            out = self.page()   # no --fresh: a copy that is used would be used here
            self.assertIn(ALWAYS_BYPASS, out)

    def test_no_dead_constant_and_no_line_for_a_settings_that_nothing_sets(self):
        # mend 8: KIT_DEFAULT is a comment, and the branch for "settings" in not_read is gone
        module = load_command()
        self.assertFalse(hasattr(module, "KIT_DEFAULT"))
        self.assertEqual(module.not_read_lines({"default_branch": "main", "not_read": ["settings"]}),
                         ["settings could not be read."])
