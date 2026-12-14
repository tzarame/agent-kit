"""test_repo_rules_git.py - git's own rules of the repository in the command repo-rules (openspec/changes/repo-rules,
G9, card #405): the hooks of pre-commit, husky, lefthook and core.hooksPath, the commitlint file, the commit message's
form, the files through Git LFS, and GitHub's rules on commits, tags and files that have no line yet. Each fact is
read from the default branch (never the working folder), and the page holds all of them within 25 lines.
The fake gh, the made-up repository and its base are taken from test_repo_rules (imported, not copied).
    python3 -m unittest discover -s tests -p 'test_repo_rules*.py'"""
import unittest

import test_repo_rules as rules_test
from test_repo_rules import API, FILES, REPO, RULES, checks, lines, pull_request, rule

# test_repo_rules deletes its class Base from its names (it is not a test of its own): Base is the base of Reading
Base = rules_test.Reading.__bases__[0]

HOOKS_TAIL = " Do not pass them by with --no-verify."
NO_GIT_FACTS = {"pre_commit": [], "husky": [], "lefthook": None, "hooks_path": None, "commitlint": None,
                "gitmessage": False, "lfs": [], "signing_key": False}


def files(more):
    """The made-up repository's files, with MORE added (a path of the default branch and its text)."""
    out = dict(FILES)
    out.update(more)
    return out


class GitRules(Base):
    """Task 1.2 (the git part): git's own rules, each a line of the page, read from origin/main."""

    def test_the_facts_of_a_repository_with_none(self):
        self.assertEqual(self.data("--fresh")["git"], NO_GIT_FACTS)
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "--no-verify"), 0, out)
        self.assertEqual(self.count_with(out, "Git LFS"), 0, out)

    def test_the_hooks_of_pre_commit_are_named(self):
        self.repo(files({".pre-commit-config.yaml": "repos:\n  - repo: https://github.com/psf/black\n"
                                                      "    hooks:\n      - id: black\n  - repo: local\n"
                                                      "    hooks:\n      - id: \"ruff\"\n        name: ruff\n"
                                                      "      - id: mypy\n"}))
        out = self.page("--fresh")
        self.assertIn("A commit runs these checks (pre-commit): black, ruff, mypy." + HOOKS_TAIL, lines(out), out)
        self.assertEqual(self.data("--fresh")["git"]["pre_commit"], ["black", "ruff", "mypy"])

    def test_more_than_eight_hooks_of_pre_commit_say_how_many_more(self):
        ids = "".join("      - id: h%d\n" % i for i in range(10))
        self.repo(files({".pre-commit-config.yaml": "repos:\n  - repo: local\n    hooks:\n" + ids}))
        out = self.page("--fresh")
        self.line_with(out, "A commit runs these checks (pre-commit): h0, h1, h2, h3, h4, h5, h6, h7, and 2 more.")
        self.assertNotIn("h8", out)

    def test_the_hooks_of_husky_are_named_in_their_order(self):
        self.repo(files({".husky/commit-msg": "npx commitlint\n", ".husky/pre-commit": "npm test\n",
                         ".husky/README.md": "# hooks\n", ".husky/pre-push": "npm run e2e\n"}))
        out = self.page("--fresh")
        self.assertIn("A commit runs the hooks of .husky: pre-commit, commit-msg, pre-push." + HOOKS_TAIL,
                      lines(out), out)

    def test_lefthook_is_present_by_its_file_name(self):
        self.repo(files({"lefthook.yaml": "pre-commit:\n  commands: {}\n"}))
        out = self.page("--fresh")
        self.assertIn("A commit runs the hooks of lefthook.yaml." + HOOKS_TAIL, lines(out), out)
        self.assertEqual(self.data("--fresh")["git"]["lefthook"], "lefthook.yaml")

    def test_the_clone_hooks_path_is_named(self):
        self.git("config", "core.hooksPath", ".githooks")
        out = self.page("--fresh")
        self.assertIn("This clone runs the hooks of .githooks on a commit and a push.", lines(out), out)
        self.assertEqual(self.data("--fresh")["git"]["hooks_path"], ".githooks")

    def test_a_commitlint_file_is_named(self):
        self.repo(files({"commitlint.config.cjs": "module.exports = {};\n"}))
        out = self.page("--fresh")
        self.assertIn("A commit's message is checked by commitlint (commitlint.config.cjs): read it before the first "
                      "commit.", lines(out), out)

    def test_a_gitmessage_file_gives_the_form_of_the_message(self):
        self.repo(files({".gitmessage": "# subject\n\n# body\n"}))
        out = self.page("--fresh")
        self.assertIn("A commit's message follows the form in .gitmessage.", lines(out), out)
        self.assertIs(self.data("--fresh")["git"]["gitmessage"], True)

    def test_the_lfs_patterns_are_named(self):
        self.repo(files({".gitattributes": "# big files\n*.psd filter=lfs diff=lfs merge=lfs -text\n"
                                             "assets/** filter=lfs diff=lfs\nREADME.md text\n"}))
        out = self.page("--fresh")
        self.assertIn("These files go through Git LFS: *.psd, assets/**.", lines(out), out)
        self.assertEqual(self.count_with(out, "Git LFS"), 1, out)

    def test_more_than_six_lfs_patterns_say_how_many_more(self):
        text = "".join("*.x%d filter=lfs\n" % i for i in range(9))
        self.repo(files({".gitattributes": text}))
        out = self.page("--fresh")
        self.line_with(out, "These files go through Git LFS: *.x0, *.x1, *.x2, *.x3, *.x4, *.x5, and 3 more.")

    def test_the_facts_are_read_from_the_default_branch_not_the_working_folder(self):
        self.write({".gitmessage": "not committed\n", ".husky/pre-commit": "npm test\n"})
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "--no-verify"), 0, out)
        self.assertEqual(self.count_with(out, ".gitmessage"), 0, out)

    def test_the_signing_key_of_the_clone_is_in_the_json(self):
        self.assertIs(self.data("--fresh")["git"]["signing_key"], False)
        self.git("config", "user.signingkey", "made-up-key")
        self.assertIs(self.data("--fresh")["git"]["signing_key"], True)

    def test_required_signatures_keeps_its_own_line(self):
        # the line of rule_line for the type stands, once; the clone has no signing key, and the same line says so
        self.answer(RULES, [pull_request(1, code_owners=True), rule("required_signatures")])
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "must be signed"), 1, out)
        self.assertEqual(self.count_with(out, "must be signed. This clone has no signing key set."), 1, out)
        self.git("config", "user.signingkey", "made-up-key")
        self.assertEqual(self.count_with(self.page("--fresh"), "no signing key"), 0)

    def test_required_linear_history_keeps_its_own_line(self):
        self.answer(RULES, [rule("required_linear_history")])
        out = self.page("--fresh")
        self.line_with(out, "linear history")
        self.assertEqual(self.count_with(out, "linear history"), 1, out)

    def test_a_tag_name_pattern_gives_its_line(self):
        self.answer(RULES, [rule("tag_name_pattern", {"name": "", "negate": False, "operator": "regex",
                                                     "pattern": "^v[0-9]"})])
        out = self.page("--fresh")
        self.assertIn("A tag is named so: match the pattern ^v[0-9].", lines(out), out)

    def test_a_negated_tag_name_pattern_says_not(self):
        self.answer(RULES, [rule("tag_name_pattern", {"name": "", "negate": True, "operator": "starts_with",
                                                     "pattern": "tmp"})])
        out = self.page("--fresh")
        self.assertIn("A tag is named so: not start with tmp.", lines(out), out)

    def test_the_page_is_25_lines_at_most_with_all_of_them_present(self):
        self.repo(files({".pre-commit-config.yaml": "repos:\n  - repo: local\n    hooks:\n      - id: black\n",
                           "lefthook.yml": "pre-commit: {}\n",
                           ".husky/pre-commit": "npm test\n",
                           "commitlint.config.js": "module.exports = {};\n",
                           ".gitmessage": "# subject\n",
                           ".gitattributes": "*.psd filter=lfs\n"}))
        self.git("config", "core.hooksPath", ".githooks")
        out = self.page("--fresh")
        self.assertLessEqual(len(lines(out)), 25, out)
        for want in ("A commit runs these checks (pre-commit): black." + HOOKS_TAIL,
                     "A commit runs the hooks of .husky: pre-commit." + HOOKS_TAIL,
                     "A commit runs the hooks of lefthook.yml." + HOOKS_TAIL,
                     "This clone runs the hooks of .githooks on a commit and a push.",
                     "A commit's message is checked by commitlint (commitlint.config.js): read it before the first "
                     "commit.",
                     "A commit's message follows the form in .gitmessage.",
                     "These files go through Git LFS: *.psd."):
            self.assertIn(want, lines(out), out)

    def test_the_git_lines_come_after_the_checks_and_before_the_merge_methods(self):
        self.repo(files({".gitmessage": "# subject\n"}))
        out = lines(self.page("--fresh"))
        at = out.index("A commit's message follows the form in .gitmessage.")
        self.assertLess(self.index_of(out, "These checks must pass"), at, out)
        self.assertLess(at, self.index_of(out, "Merge methods allowed"), out)

    def index_of(self, out, start):
        return next(i for i, x in enumerate(out) if x.startswith(start))
