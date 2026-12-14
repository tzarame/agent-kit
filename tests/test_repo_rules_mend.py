"""test_repo_rules_mend.py - the mends of the review of the whole (card #404, openspec/changes/repo-rules, the
work-cards W17) on the command content/plugins/agent-kit/bin/repo-rules: a line said once, a missing default branch
said, a gh failure that is not the network, and a GitHub address with a port.
The fake gh, the made-up repository and its base are taken from test_repo_rules (imported, not copied).
    python3 -m unittest discover -s tests -p 'test_repo_rules*.py'"""
import importlib.machinery, importlib.util, os, sys, unittest

import test_repo_rules as rules_test
from test_repo_rules import ALWAYS_BYPASS, API, CMD, OWNERS, REPO, RULES, checks, lines, pull_request, rule

# test_repo_rules deletes its class Base from its names (it is not a test of its own): Base is the base of Reading
Base = rules_test.Reading.__bases__[0]


def load_command():
    """The command as a module (its main is not run): for repo_of."""
    loader = importlib.machinery.SourceFileLoader("repo_rules_command", CMD)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TheMends(Base):
    """One test (or more) for each mend of the review, each failing without its mend."""

    def test_a_cut_page_keeps_what_matters(self):
        # mend 1: a page cut by many rules keeps the pull request, the checks and the bypass; the line before the two
        # ALWAYS lines says how many lines are left out
        rules = [pull_request(), checks(*("ci%d" % i for i in range(30)))] + [rule("type_%d" % i) for i in range(25)]
        self.answer(RULES, rules)
        self.answer(API, dict(REPO, permissions={"admin": True, "maintain": True, "push": True, "triage": True,
                                                 "pull": True}))
        out = self.page("--fresh")
        self.assertLessEqual(len(lines(out)), 25, out)
        self.line_with(out, "only by a pull request")
        self.line_with(out, "ci0")
        self.line_with(out, "admin", OWNERS)
        self.assertIn(ALWAYS_BYPASS, lines(out)[-2], out)
        self.assertIn("workflow", lines(out)[-1], out)
        self.assertRegex(lines(out)[-3], r"^\d+ more lines: repo-rules --json$", out)

    def test_thirty_rules_of_checks_do_not_push_the_bypass_out(self):
        # mend 1, the card's own case: 30 separate rules of required checks, each a line of its own
        self.answer(RULES, [pull_request()] + [checks("ci%d" % i) for i in range(30)])
        self.answer(API, dict(REPO, permissions={"admin": True, "push": True, "pull": True}))
        out = self.page("--fresh")
        self.assertLessEqual(len(lines(out)), 25, out)
        self.line_with(out, "only by a pull request")
        self.line_with(out, "admin", OWNERS)
        self.assertRegex(lines(out)[-3], r"^\d+ more lines: repo-rules --json$", out)

    def test_a_line_said_twice_is_said_once(self):
        # mend 2: two rulesets that give the same rule give one line
        self.answer(RULES, [rule("deletion"), rule("deletion")])
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "The branch cannot be deleted."), 1, out)

    def test_a_missing_default_branch_is_said(self):
        # mend 3: the clone has no origin/main (the ref deleted): the files are not read, and one line says so
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        out = self.page("--fresh")
        self.assertIn("The files of the default branch could not be read: this clone has no origin/main "
                      "(git fetch origin).", lines(out), out)
        self.assertEqual(self.count_with(out, "could not be read: this clone"), 1, out)
        self.assertEqual(self.data("--fresh")["not_read"], ["files"])

    def test_a_gh_failure_that_is_not_the_network(self):
        # mend 4: gh exits 3 with "boom" on stderr, no HTTP status, no sign-in and no connection message
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write("#!%s -I\nimport sys\nsys.stderr.write('boom\\n')\nsys.exit(3)\n" % sys.executable)
        out = self.page("--fresh")
        self.assertEqual(lines(out), ["gh failed (exit 3): repo-rules --fresh tries again."], out)
        self.assertNotIn("boom", out)

    def test_a_github_address_with_a_port_is_github(self):
        # mend 5: the port of ssh and https addresses is not a path
        repo_of = load_command().repo_of
        self.assertEqual(repo_of("ssh://git@github.com:22/O/R.git"), ("O", "R"))
        self.assertEqual(repo_of("https://github.com:443/O/R.git"), ("O", "R"))
        self.assertEqual(repo_of("git@github.com:O/R.git"), ("O", "R"))

