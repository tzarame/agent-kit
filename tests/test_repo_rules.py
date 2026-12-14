"""test_repo_rules.py - the command repo-rules of the plugin agent-kit (content/plugins/agent-kit/bin/repo-rules,
openspec/changes/repo-rules): what it reads, the page, what could not be read, and the copy.
A temp HOME; a PATH with a fake gh (it answers by its arguments from files the test writes, and logs each call)
and the real git; a made-up repository with the remote https://github.com/acme/widgets.git and a ref origin/main.
Nothing reaches GitHub. The classes are run by name by the fill cards: Reading, ThePage, NotRead, TheCopy.
    python3 -m unittest discover -s tests"""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest

from kit.io import ROOT

CMD = os.path.join(ROOT, "content", "plugins", "agent-kit", "bin", "repo-rules")
URL = "https://github.com/acme/widgets.git"
# a made-up token, made here so that no file holds a text shaped like one; it is never to be printed nor kept
TOKEN = "gh" + "s_" + "Zq7" * 12
# a remote whose URL holds the token, as a credential line of the App gives it
TOKEN_URL = "https://x-access-token:" + TOKEN + "@" + "github.com/acme/widgets.git"
API = "repos/acme/widgets"
RULES = API + "/rules/branches/main"
PROTECTION = API + "/branches/main/protection"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false",
       "-c", "init.defaultBranch=main"]

# The fake gh. FAKE_DIR/api/PATH.json is the answer to `gh api PATH`; FAKE_DIR/api/PATH.status, when there, is the
# status of an error (the body is printed as gh does, the message on stderr, exit 1); a path with no file is a 404.
# FAKE_DIR/offline: no network. FAKE_DIR/signed_out: gh not signed in. FAKE_DIR/hang: no answer for a minute.
FAKE_GH = r'''#!%s -I
import json, os, sys, time
args = sys.argv[1:]
d = os.environ["FAKE_DIR"]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
def has(name):
    return os.path.exists(os.path.join(d, name))
if has("hang"):
    time.sleep(60)
if has("offline"):
    sys.stderr.write("error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com\n")
    sys.exit(1)
if has("signed_out"):
    sys.stderr.write("To get started with GitHub CLI, please run:  gh auth login\n"
                     "Alternatively, populate the GH_TOKEN environment variable with a GitHub API authentication token.\n")
    sys.exit(4)
if args[:2] == ["auth", "status"]:
    print("github.com\n  Logged in to github.com account acme-bot (GH_TOKEN)")
    sys.exit(0)
if not args or args[0] != "api":
    sys.stderr.write("the fake gh answers only api and auth status\n")
    sys.exit(2)
VALUED = {"-H", "--header", "-X", "--method", "--cache", "-p", "--preview", "--hostname", "-q", "--jq",
          "-t", "--template", "-f", "-F", "--field", "--raw-field", "--input"}
path, i = None, 1
while i < len(args):
    a = args[i]
    if a in ("-q", "--jq", "-t", "--template") or a.startswith(("--jq=", "--template=")):
        sys.stderr.write("the fake gh takes no --jq nor --template\n")
        sys.exit(2)
    if a in VALUED:
        i += 2
        continue
    if not a.startswith("-") and path is None:
        path = a
    i += 1
path = (path or "").lstrip("/").split("?")[0]
base = os.path.join(d, "api", path)
body = open(base + ".json").read() if os.path.exists(base + ".json") else '{"message":"Not Found","status":"404"}'
status = open(base + ".status").read().strip() if os.path.exists(base + ".status") else (
    "200" if os.path.exists(base + ".json") else "404")
if status == "200":
    sys.stdout.write(body)
    sys.exit(0)
sys.stdout.write(body)
sys.stderr.write("gh: %%s (HTTP %%s)\n" %% (json.loads(body).get("message", "error"), status))
sys.exit(1)
'''

REPO = {"id": 1, "name": "widgets", "full_name": "acme/widgets", "private": False, "default_branch": "main",
        "allow_merge_commit": True, "allow_squash_merge": True, "allow_rebase_merge": False,
        "allow_auto_merge": False, "delete_branch_on_merge": True,
        "permissions": {"admin": False, "maintain": False, "push": True, "triage": True, "pull": True}}


def rule(type_, parameters=None):
    """A rule as rules/branches gives it, from a ruleset of the repository."""
    r = {"type": type_, "ruleset_source_type": "Repository", "ruleset_source": "acme/widgets", "ruleset_id": 42}
    if parameters is not None:
        r["parameters"] = parameters
    return r


def pull_request(approvals=1, code_owners=False, reviewers=None):
    p = {"required_approving_review_count": approvals, "dismiss_stale_reviews_on_push": True,
         "require_code_owner_review": code_owners, "require_last_push_approval": False,
         "required_review_thread_resolution": False, "allowed_merge_methods": ["merge", "squash", "rebase"]}
    if reviewers is not None:
        p["required_reviewers"] = reviewers
    return rule("pull_request", p)


def checks(*names):
    return rule("required_status_checks", {"strict_required_status_checks_policy": False,
                                           "do_not_enforce_on_create": False,
                                           "required_status_checks": [{"context": n, "integration_id": 15368}
                                                                      for n in names]})


NOT_PROTECTED = {"message": "Branch not protected", "status": "404"}
FORBIDDEN = {"message": "Resource not accessible by integration", "status": "403"}

# the files of the default branch
FILES = {
    ".github/CODEOWNERS": ".github/** @acme/ops\n",
    ".github/workflows/tests.yml": "name: tests\non:\n  pull_request:\n    types: [opened, synchronize]\n"
                                   "  push:\n    branches: [main]\njobs:\n  t:\n    runs-on: ubuntu-latest\n",
    ".github/workflows/lint.yml": "name: lint\non: [push]\njobs:\n  l:\n    runs-on: ubuntu-latest\n",
    ".github/pull_request_template.md": "## What\n\n## Why\n",
    ".github/ISSUE_TEMPLATE/bug.yml": "name: Bug\ndescription: a bug\nbody:\n  - type: textarea\n"
                                      "    attributes:\n      label: What happened\n",
    "CONTRIBUTING.md": "# Contributing\n\nOne change, one pull request.\n",
    "README.md": "# widgets\n",
}

# GitHub's rule types on a branch today, each alone: the words its line holds (lowercase)
TYPES = [
    (pull_request(2), ["only by a pull request", "2 approval"]),
    (checks("debian"), ["debian", "must pass"]),
    (pull_request(1, reviewers=[{"minimum_approvals": 1, "file_patterns": ["e2e/**"],
                                 "reviewer": {"id": 7, "type": "Team"}}]), ["e2e/**", "approval", "own pull request"]),
    (rule("deletion"), ["cannot be deleted"]),
    (rule("non_fast_forward"), ["force"]),
    (rule("creation"), ["created"]),
    (rule("update", {"update_allows_fetch_and_merge": False}), ["update"]),
    (rule("required_linear_history"), ["linear history"]),
    (rule("required_signatures"), ["signed"]),
    (rule("merge_queue", {"check_response_timeout_minutes": 60, "grouping_strategy": "ALLGREEN",
                          "max_entries_to_build": 5, "max_entries_to_merge": 5, "merge_method": "SQUASH",
                          "min_entries_to_merge": 1, "min_entries_to_merge_wait_minutes": 5}), ["merge queue"]),
    (rule("required_deployments", {"required_deployment_environments": ["staging"]}), ["staging", "deploy"]),
    (rule("commit_message_pattern", {"name": "", "negate": False, "operator": "starts_with", "pattern": "feat"}),
     ["commit message", "feat"]),
    (rule("commit_author_email_pattern", {"name": "", "negate": False, "operator": "ends_with",
                                          "pattern": "example.com"}), ["author", "example.com"]),
    (rule("committer_email_pattern", {"name": "", "negate": False, "operator": "ends_with",
                                      "pattern": "example.com"}), ["committer", "example.com"]),
    (rule("branch_name_pattern", {"name": "", "negate": False, "operator": "regex", "pattern": "^card/"}),
     ["branch", "^card/"]),
    (rule("file_path_restriction", {"restricted_file_paths": ["secrets/**"]}), ["secrets/**"]),
    (rule("max_file_path_length", {"max_file_path_length": 200}), ["200"]),
    (rule("file_extension_restriction", {"restricted_file_extensions": ["*.exe"]}), ["*.exe"]),
    (rule("max_file_size", {"max_file_size": 10}), ["10 mb"]),
    (rule("workflows", {"do_not_enforce_on_create": False, "workflows": [
        {"path": ".github/workflows/check.yml", "repository_id": 1, "ref": "refs/heads/main"}]}), ["check.yml"]),
    (rule("code_scanning", {"code_scanning_tools": [{"tool": "CodeQL", "alerts_threshold": "errors",
                                                      "security_alerts_threshold": "high_or_higher"}]}), ["codeql"]),
    (rule("copilot_code_review", {"review_on_push": True, "review_draft_pull_requests": False}), ["copilot"]),
]
ALWAYS_BYPASS = "bypass a rule is not known until tried"
OWNERS = "owner's to allow"


def lines(text):
    return [x for x in text.splitlines() if x.strip()]


@unittest.skipUnless(shutil.which("git"), "git is missing")
class Base(unittest.TestCase):
    """A temp HOME, the fake gh, the answers of a repository with rules, and a clone of it in work/."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        t = self.t = os.path.realpath(self._t.name)
        self.home, self.bin, self.nogh = (os.path.join(t, x) for x in ("home", "bin", "nogh"))
        self.fake, self.log, self.work = os.path.join(t, "fake"), os.path.join(t, "gh.log"), os.path.join(t, "work")
        for d in (self.home, self.bin, self.nogh, self.fake):
            os.makedirs(d)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH % sys.executable)
        os.chmod(gh, 0o755)
        for b in (self.bin, self.nogh):
            os.symlink(shutil.which("git"), os.path.join(b, "git"))
        self.answer(API, REPO)
        self.answer(RULES, [pull_request(1, code_owners=True), checks("debian", "fedora", "cachyos")])
        self.answer(PROTECTION, NOT_PROTECTED, 404)
        self.repo(FILES)
        self.limit = "4"

    def tearDown(self):
        self._t.cleanup()

    def answer(self, path, body, status=200):
        base = os.path.join(self.fake, "api", path)
        os.makedirs(os.path.dirname(base), exist_ok=True)
        with open(base + ".json", "w") as f:
            json.dump(body, f)
        if status == 200:
            if os.path.exists(base + ".status"):
                os.remove(base + ".status")
        else:
            with open(base + ".status", "w") as f:
                f.write(str(status))

    def fake_state(self, name, on=True):
        p = os.path.join(self.fake, name)
        if on:
            open(p, "w").close()
        elif os.path.exists(p):
            os.remove(p)

    def git(self, *args, cwd=None):
        r = subprocess.run(GIT + list(args), cwd=cwd or self.work, capture_output=True, encoding="utf-8",
                           env=self.env(self.bin), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def repo(self, files, url=URL):
        """A new clone in work/: FILES committed as origin/main, the remote origin at URL (None: no remote)."""
        shutil.rmtree(self.work, ignore_errors=True)
        os.makedirs(self.work)
        self.git("init", "-q")
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "the default branch")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        if url:
            self.git("remote", "add", "origin", url)

    def write(self, files):
        for path, text in files.items():
            p = os.path.join(self.work, path)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)

    def env(self, path):
        return {"HOME": self.home, "PATH": path, "FAKE_DIR": self.fake, "FAKE_LOG": self.log, "GH_TOKEN": TOKEN,
                "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1", "REPO_RULES_LIMIT": getattr(self, "limit", "4")}

    def run_cmd(self, *args, cwd=None, gh=True):
        """Runs repo-rules; checks what holds in every case: exit 0, no token printed, every call of gh a read."""
        if os.path.exists(self.log):
            os.remove(self.log)
        start = time.monotonic()
        r = subprocess.run([sys.executable, "-I", CMD] + list(args), cwd=cwd or self.work, capture_output=True,
                           encoding="utf-8", env=self.env(self.bin if gh else self.nogh), timeout=60,
                           stdin=subprocess.DEVNULL)
        self.elapsed = time.monotonic() - start
        self.assertEqual(r.returncode, 0, "rc=%d\nstdout:\n%s\nstderr:\n%s" % (r.returncode, r.stdout, r.stderr))
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr, r.stderr)
        for call in self.calls():
            self.assertIn(call[:1], (["api"], ["auth"]), call)
            if call[0] == "auth":
                self.assertEqual(call, ["auth", "status"])
                continue
            for i, a in enumerate(call):
                self.assertNotIn(a.split("=")[0], ("-f", "-F", "--field", "--raw-field", "--input"), call)
                if a in ("-X", "--method"):
                    self.assertEqual(call[i + 1].upper(), "GET", call)
                if a.startswith(("--method=", "-X=")):
                    self.assertEqual(a.split("=", 1)[1].upper(), "GET", call)
        return r.stdout

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(x) for x in f if x.strip()]

    def paths(self):
        """The API paths of the logged calls of gh."""
        out = []
        for c in self.calls():
            if c[:1] == ["api"]:
                rest = [a for i, a in enumerate(c[1:], 1) if not a.startswith("-")
                        and c[i - 1] not in ("-H", "--header", "-X", "--method", "--cache", "-p", "--preview",
                                             "--hostname")]
                out.append(rest[0].lstrip("/").split("?")[0] if rest else "")
        return out

    def data(self, *args):
        out = self.run_cmd("--json", *args)
        try:
            return json.loads(out)
        except ValueError:
            self.fail("--json printed no JSON:\n" + out)

    def page(self, *args, **kw):
        return self.run_cmd(*args, **kw)

    def line_with(self, out, *words):
        """The first line of OUT holding all WORDS, case aside; fails when there is none."""
        for x in lines(out):
            if all(w.lower() in x.lower() for w in words):
                return x
        self.fail("no line holds %r in the page:\n%s" % (words, out))

    def count_with(self, out, *words):
        return sum(all(w.lower() in x.lower() for w in words) for x in lines(out))

    def copy(self):
        return os.path.join(self.home, ".cache", "agent-kit", "repo-rules", "acme_widgets.json")

    def age(self, seconds):
        t = time.time() - seconds
        os.utime(self.copy(), (t, t))


class Reading(Base):
    """Task 1.1: the repository of the folder, the calls of gh, the files from the default branch, --json."""

    def test_the_repository_from_an_https_remote(self):
        d = self.data()
        self.assertEqual(d["repo"], "acme/widgets")
        self.assertIn(API, self.paths())
        self.assertIn(RULES, self.paths())

    def test_the_repository_from_an_ssh_remote(self):
        for url in ("git@github.com:acme/widgets.git", "ssh://git@github.com/acme/widgets.git",
                    "git@github.com:acme/widgets"):
            with self.subTest(url=url):
                self.repo(FILES, url)
                self.assertEqual(self.data("--fresh")["repo"], "acme/widgets")
                self.assertIn(RULES, self.paths())

    def test_a_remote_with_a_token_in_its_url(self):
        self.repo(FILES, TOKEN_URL)
        d = self.data()   # run_cmd checks that the token is not printed
        self.assertEqual(d["repo"], "acme/widgets")

    def test_every_call_of_gh_is_a_read(self):
        self.data()   # run_cmd checks every call: api or auth status, a GET, no field, no input
        self.assertGreaterEqual(len(self.calls()), 2)
        rest = [p for p in self.paths() if not p.startswith(API + "/rulesets")]   # the rulesets: the rules on tags
        self.assertTrue(set(rest) <= {API, RULES, PROTECTION}, self.paths())
        self.assertIn(PROTECTION, self.paths())

    def test_codeowners_is_taken_from_the_default_branch(self):
        for place in ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS"):
            with self.subTest(place=place):
                files = {k: v for k, v in FILES.items() if k != ".github/CODEOWNERS"}
                files[place] = ".github/** @acme/ops\n"
                self.repo(files)
                self.write({place: "* @acme/devs\n"})            # the branch's own edit, committed here
                self.git("commit", "-q", "-am", "a branch's CODEOWNERS")
                self.write({place: "* @acme/devs\nsrc/** @acme/devs\n"})   # and the working tree's
                out = self.run_cmd("--json", "--fresh")
                d = json.loads(out)
                self.assertEqual(d["codeowners"], {"path": place, "entries": [
                    {"pattern": ".github/**", "owners": ["@acme/ops"]}]})
                self.assertNotIn("acme/devs", out)

    def test_json_holds_each_part_read(self):
        d = self.data()
        self.assertEqual(set(d) - {"tag_rules", "git"}, {"repo", "default_branch", "settings", "permissions", "rules", "protection",
                                  "codeowners", "workflows", "forms", "contributing", "not_read"})
        self.assertEqual(d["default_branch"], "main")
        self.assertEqual(d["settings"], {"allow_merge_commit": True, "allow_squash_merge": True,
                                         "allow_rebase_merge": False, "allow_auto_merge": False})
        self.assertIs(d["permissions"]["push"], True)
        self.assertIs(d["permissions"]["admin"], False)
        self.assertEqual([r["type"] for r in d["rules"]], ["pull_request", "required_status_checks"])
        self.assertEqual(d["rules"][1]["parameters"]["required_status_checks"][2]["context"], "cachyos")
        self.assertIsNone(d["protection"])
        self.assertEqual(d["codeowners"]["path"], ".github/CODEOWNERS")
        wf = {w["file"]: w for w in d["workflows"]}
        self.assertEqual(set(wf), {".github/workflows/tests.yml", ".github/workflows/lint.yml"})
        self.assertEqual(wf[".github/workflows/tests.yml"]["name"], "tests")
        self.assertEqual(sorted(wf[".github/workflows/tests.yml"]["on"]), ["pull_request", "push"])
        self.assertEqual(wf[".github/workflows/lint.yml"]["on"], ["push"])
        self.assertEqual(d["forms"], {"pull_request": [".github/pull_request_template.md"],
                                      "issue": [".github/ISSUE_TEMPLATE/bug.yml"]})
        self.assertEqual(d["contributing"], "CONTRIBUTING.md")
        self.assertEqual(d["not_read"], [])

    def test_the_files_of_the_working_tree_are_not_read(self):
        self.write({".github/workflows/new.yml": "name: new\non: [push]\n", "CONTRIBUTING.md": "changed\n"})
        os.remove(os.path.join(self.work, ".github", "ISSUE_TEMPLATE", "bug.yml"))
        d = self.data()
        self.assertNotIn(".github/workflows/new.yml", [w["file"] for w in d["workflows"]])
        self.assertEqual(d["forms"]["issue"], [".github/ISSUE_TEMPLATE/bug.yml"])

    def test_no_token_in_the_output(self):
        self.repo(FILES, TOKEN_URL)
        out = self.run_cmd("--json", "--fresh")
        self.assertNotIn(TOKEN, out)
        self.assertNotIn("x-access-token", out)


class ThePage(Base):
    """Task 1.2: the page is conclusions, a line each, 25 lines at most."""

    def test_a_pull_request_and_named_checks(self):
        out = self.page("--fresh")
        self.line_with(out, "only by a pull request", "main")
        self.line_with(out, "must pass")
        for name in ("debian", "fedora", "cachyos"):
            self.assertIn(name, out)

    def test_a_team_s_approval_for_a_path(self):
        out = self.page("--fresh")   # a review of code owners, and .github/** @acme/ops in CODEOWNERS
        self.line_with(out, ".github/**", "acme/ops", "approval", "own pull request")

    def test_a_line_for_each_rule_type_of_github(self):
        for r, words in TYPES:
            with self.subTest(type=r["type"], words=words):
                self.answer(RULES, [r])
                out = self.page("--fresh")
                self.line_with(out, *words)
                self.assertNotIn("not known to the kit", out)

    def test_a_rule_of_an_unknown_type(self):
        self.answer(RULES, [pull_request(1), rule("quantum_lock", {"level": 3})])
        out = self.page("--fresh")
        self.line_with(out, "quantum_lock", "not known to the kit")
        self.line_with(out, "only by a pull request")

    def test_no_rule_and_no_required_check(self):
        self.answer(RULES, [])
        out = self.page("--fresh")
        self.assertEqual(self.count_with(out, "no rule and no required check"), 1, out)
        self.assertNotIn("only by a pull request", out)

    def test_many_rules_give_25_lines_at_most(self):
        self.answer(RULES, [r for r, _ in TYPES] + [rule("quantum_lock"), rule("tachyon_gate")])
        out = self.page("--fresh")
        self.assertLessEqual(len(lines(out)), 25, out)
        self.line_with(out, "only by a pull request")

    def test_the_merge_methods_and_auto_merge(self):
        out = self.page("--fresh")   # merge commit and squash, no rebase, no auto-merge
        self.line_with(out, "merge commit", "squash")
        self.line_with(out, "auto-merge is not allowed")
        self.answer(API, dict(REPO, allow_merge_commit=False, allow_rebase_merge=False, allow_auto_merge=True))
        out = self.page("--fresh")
        self.line_with(out, "squash", "only")
        self.line_with(out, "auto-merge is allowed")

    def test_the_workflows_of_the_default_branch(self):
        out = self.page("--fresh")
        self.line_with(out, "tests", "pull", "push")
        self.line_with(out, "lint", "push")

    def test_the_forms_and_contributing(self):
        out = self.page("--fresh")
        self.line_with(out, "pull_request_template.md")
        self.line_with(out, "bug.yml")
        self.line_with(out, "CONTRIBUTING.md")

    def test_a_token_that_could_pass_a_rule(self):
        self.answer(API, dict(REPO, permissions={"admin": True, "maintain": True, "push": True, "triage": True,
                                                 "pull": True}))
        out = self.page("--fresh")
        self.line_with(out, "only by a pull request")
        self.line_with(out, "admin", OWNERS)


class NotRead(Base):
    """Task 1.3: what could not be read is said in one line, and the exit code is 0."""

    def test_a_403_on_the_branch_protection(self):
        self.answer(PROTECTION, FORBIDDEN, 403)
        out = self.page("--fresh")
        self.line_with(out, "only by a pull request")
        self.line_with(out, "must pass")
        self.assertEqual(self.count_with(out, "branch protection could not be read"), 1, out)
        d = self.data("--fresh")
        self.assertEqual(d["not_read"], ["protection"])
        self.assertEqual(d["repo"], "acme/widgets")

    def test_no_gh_on_the_path(self):
        out = self.page("--fresh", gh=False)
        self.assertEqual(len(lines(out)), 1, out)
        self.line_with(out, "gh", "PATH")

    def test_gh_not_signed_in(self):
        self.fake_state("signed_out")
        out = self.page("--fresh")
        self.assertEqual(len(lines(out)), 1, out)
        self.line_with(out, "not signed in")

    def test_no_network(self):
        self.fake_state("offline")
        out = self.page("--fresh")
        self.assertEqual(len(lines(out)), 1, out)
        self.line_with(out, "not read", "repo-rules --fresh")

    def test_a_folder_that_is_no_git_repository(self):
        plain = os.path.join(self.t, "plain")
        os.makedirs(plain)
        for args in ((), ("--json",), ("--fresh",)):
            with self.subTest(args=args):
                out = self.run_cmd(*args, cwd=plain)
                self.assertEqual(len(lines(out)), 1, out)
                self.line_with(out, "git")
                self.assertEqual(self.calls(), [])

    def test_a_remote_not_on_github(self):
        for url in ("https://gitlab.com/acme/widgets.git", "git" + "@gitlab.com:acme/widgets.git", None):
            with self.subTest(url=url):
                self.repo(FILES, url)
                out = self.run_cmd()
                self.assertEqual(len(lines(out)), 1, out)
                self.line_with(out, "GitHub")
                self.assertEqual(self.calls(), [])

    def test_the_two_lines_always_there(self):
        for rules in ([pull_request(1)], []):
            with self.subTest(rules=len(rules)):
                self.answer(RULES, rules)
                out = self.page("--fresh")
                self.line_with(out, ALWAYS_BYPASS, OWNERS)
                self.line_with(out, "workflow file", "not known until tried")

    def test_a_wrong_option_is_the_only_failure(self):
        r = subprocess.run([sys.executable, "-I", CMD, "--no-such-option"], cwd=self.work, capture_output=True,
                           encoding="utf-8", env=self.env(self.bin), timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(self.calls(), [])
        r = subprocess.run([sys.executable, "-I", CMD, "--help"], cwd=self.work, capture_output=True,
                           encoding="utf-8", env=self.env(self.bin), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--json", r.stdout)
        self.assertIn("--fresh", r.stdout)
        # and what follows is read as usual, with exit 0
        self.line_with(self.page("--fresh"), "only by a pull request")


class TheCopy(Base):
    """Task 2.1: the copy in ~/.cache/agent-kit/repo-rules/, its age, --fresh, the limit."""

    def test_a_copy_an_hour_old_is_used_and_gh_not_called(self):
        self.page()
        self.assertTrue(os.path.isfile(self.copy()), "no copy at " + self.copy())
        self.age(3600)
        out = self.page()
        self.assertEqual(self.calls(), [])
        self.line_with(out, "only by a pull request")
        self.assertEqual(json.loads(self.run_cmd("--json"))["repo"], "acme/widgets")
        self.assertEqual(self.calls(), [])

    def test_an_old_copy_and_a_gh_that_does_not_answer(self):
        self.limit = "1"
        self.page()
        self.age(3 * 24 * 3600)
        self.fake_state("hang")
        out = self.page()
        self.assertLess(self.elapsed, 1 + 4, "the limit was 1 second")
        self.assertGreaterEqual(len(self.calls()), 1)
        self.line_with(out, "only by a pull request")
        self.line_with(out, "3 days")

    def test_an_old_copy_and_no_network(self):
        self.page()
        self.age(3 * 24 * 3600)
        self.fake_state("offline")
        out = self.page()
        self.line_with(out, "only by a pull request")
        self.line_with(out, "3 days")

    def test_no_copy_and_no_network(self):
        self.fake_state("offline")
        out = self.page()
        self.assertEqual(len(lines(out)), 1, out)
        self.line_with(out, "repo-rules --fresh")
        self.assertFalse(os.path.exists(self.copy()))

    def test_no_copy_and_a_gh_that_does_not_answer(self):
        self.limit = "1"
        self.fake_state("hang")
        out = self.page()
        self.assertLess(self.elapsed, 1 + 4, "the limit was 1 second")
        self.assertEqual(len(lines(out)), 1, out)
        self.line_with(out, "repo-rules --fresh")

    def test_an_old_copy_is_read_again(self):
        self.page()
        self.age(2 * 24 * 3600)
        self.answer(RULES, [pull_request(1), checks("debian", "arch")])
        out = self.page()
        self.assertIn(RULES, self.paths())
        self.assertIn("arch", out)
        self.assertLess(time.time() - os.path.getmtime(self.copy()), 600)

    def test_fresh_reads_gh_even_with_a_fresh_copy(self):
        self.page()
        self.answer(RULES, [pull_request(1), checks("debian", "arch")])
        self.assertNotIn("arch", self.page())
        self.assertEqual(self.calls(), [])
        self.age(60)
        before = os.path.getmtime(self.copy())
        out = self.page("--fresh")
        self.assertIn(RULES, self.paths())
        self.assertIn("arch", out)
        self.assertGreater(os.path.getmtime(self.copy()), before)
        with open(self.copy()) as f:
            self.assertIn("arch", f.read())

    def test_the_copy_is_under_home_and_holds_no_token(self):
        self.repo(FILES, TOKEN_URL)
        self.page("--fresh")
        self.assertTrue(self.copy().startswith(self.home + os.sep))
        with open(self.copy()) as f:
            text = f.read()
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("x-access-token", text)
        self.assertEqual(json.loads(text)["repo"], "acme/widgets")


del Base   # not a test of its own


if __name__ == "__main__":
    unittest.main()
