"""test_session_repo_rules.py - the SessionStart hook of the plugin agent-kit that gives the session the page of the
rules of its GitHub repository (content/plugins/agent-kit/scripts/session-repo-rules.sh, openspec/changes/repo-rules,
the requirement "A session gets the page at its start"): a fresh copy, no answer from GitHub, no copy and no network,
and what the hook gives nothing for.
A temp HOME; a PATH with a fake gh (test_repo_rules.FAKE_GH: it logs each call) and the real git; a folder that is a
git repository whose remote origin is https://github.com/acme/widgets.git. Nothing reaches GitHub.
    python3 -m unittest discover -s tests"""
import json, os, shutil, subprocess, sys, tempfile, time, unittest

from kit.io import ROOT
from test_repo_rules import FAKE_GH, GIT

PLUGIN = os.path.join(ROOT, "content", "plugins", "agent-kit")
HOOK = os.path.join(PLUGIN, "scripts", "session-repo-rules.sh")
CMD = os.path.join(PLUGIN, "bin", "repo-rules")
URL = "https://github.com/acme/widgets.git"
# a copy of acme/widgets as the command keeps it (~/.cache/agent-kit/repo-rules/OWNER_REPO.json)
COPY = {"repo": "acme/widgets", "default_branch": "main",
        "settings": {"allow_merge_commit": True, "allow_squash_merge": True, "allow_rebase_merge": False,
                     "allow_auto_merge": False},
        "permissions": {"admin": False, "maintain": False, "push": True},
        "rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 1}}],
        "protection": None, "tag_rules": None, "codeowners": None, "workflows": [],
        "forms": {"pull_request": [], "issue": []}, "contributing": None, "not_read": []}


class TheSessionRepoRules(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        t = self.t = os.path.realpath(self._t.name)
        self.home, self.bin = (os.path.join(t, x) for x in ("home", "bin"))
        self.fake, self.log, self.work = os.path.join(t, "fake"), os.path.join(t, "gh.log"), os.path.join(t, "work")
        for d in (self.home, self.bin, self.fake, self.work):
            os.makedirs(d)
        for tool in ("git", "python3"):
            os.symlink(shutil.which(tool), os.path.join(self.bin, tool))
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH % sys.executable)
        os.chmod(gh, 0o755)
        self.limit = "4"
        # the fake gh first; the system folders after it, for bash, git and the coreutils the hook uses
        self.path = self.bin + os.pathsep + "/usr/bin:/bin"
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "the default branch")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("remote", "add", "origin", URL)

    def tearDown(self):
        self._t.cleanup()

    def git(self, *args):
        r = subprocess.run(GIT + list(args), cwd=self.work, capture_output=True, encoding="utf-8",
                           env={"HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                                "GIT_CONFIG_NOSYSTEM": "1"}, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def copy_path(self):
        return os.path.join(self.home, ".cache", "agent-kit", "repo-rules", "acme_widgets.json")

    def copy(self, age):
        """the copy of acme/widgets, its mtime the age in seconds"""
        p = self.copy_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(COPY, f)
        m = time.time() - age
        os.utime(p, (m, m))

    def gh_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return f.read().splitlines()

    def env(self, path, extra=None):
        env = {"HOME": self.home, "PATH": path, "FAKE_DIR": self.fake, "FAKE_LOG": self.log, "LANG": "C.UTF-8",
               "GIT_CONFIG_NOSYSTEM": "1", "REPO_RULES_LIMIT": self.limit}
        env.update(extra or {})
        return env

    def hook(self, path=None, extra=None, script=HOOK):
        """(the output) of the hook on the session's stdin, run in the folder of the session; it must exit 0 and
        print nothing on stderr"""
        start = time.monotonic()
        r = subprocess.run(["bash", script], cwd=self.work, input='{"hook_event_name":"SessionStart"}',
                           capture_output=True, encoding="utf-8", env=self.env(path or self.path, extra),
                           timeout=60)
        self.elapsed = time.monotonic() - start
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def command(self, path=None):
        """the output of the command itself with no option, in the same state"""
        r = subprocess.run([CMD], cwd=self.work, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                           env=self.env(path or self.path), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_a_fresh_copy_gives_the_page_and_gh_is_not_called(self):
        self.copy(3600)
        for extra in (None, {"AGENT_KIT_PROMPT": "1"}, {"AGENT_KIT_PROMPT": "0"}):
            out = self.hook(extra=extra)
            self.assertEqual(out, self.command().rstrip("\n") + "\n")
            self.assertIn("only by a pull request", out)
        self.assertEqual(self.gh_calls(), [])

    def test_an_old_copy_and_a_gh_that_does_not_answer_ends_in_time(self):
        self.limit = "1"
        self.copy(3 * 24 * 3600)
        open(os.path.join(self.fake, "hang"), "w").close()
        out = self.hook()
        self.assertLess(self.elapsed, 1 + 4, "the limit was 1 second")
        self.assertGreaterEqual(len(self.gh_calls()), 1)
        self.assertIn("only by a pull request", out)
        self.assertIn("3 days", out)

    def test_no_copy_and_no_network_gives_one_line_to_read_the_rules_later(self):
        open(os.path.join(self.fake, "offline"), "w").close()
        out = self.hook()
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("repo-rules --fresh", out)
        self.assertFalse(os.path.exists(self.copy_path()))

    def test_a_folder_that_is_no_github_repository_gets_nothing(self):
        self.git("remote", "set-url", "origin", "https://gitlab.com/acme/widgets.git")
        self.copy(3600)
        self.assertEqual(self.hook(), "")
        self.git("remote", "remove", "origin")
        self.assertEqual(self.hook(), "")
        self.assertEqual(self.gh_calls(), [])

    def test_a_folder_that_is_no_git_repository_gets_nothing(self):
        plain = os.path.join(self.t, "plain")
        os.makedirs(plain)
        r = subprocess.run(["bash", HOOK], cwd=plain, input="{}", capture_output=True, encoding="utf-8",
                           env=self.env(self.path), timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_a_missing_command_gives_nothing(self):
        """a copy of the hook with no bin/ beside it"""
        plugin = os.path.join(self.t, "plugin")
        os.makedirs(os.path.join(plugin, "scripts"))
        shutil.copy(HOOK, os.path.join(plugin, "scripts", "session-repo-rules.sh"))
        self.assertEqual(self.hook(script=os.path.join(plugin, "scripts", "session-repo-rules.sh")), "")

    def test_a_command_that_fails_gives_nothing(self):
        plugin = os.path.join(self.t, "plugin")
        os.makedirs(os.path.join(plugin, "scripts"))
        os.makedirs(os.path.join(plugin, "bin"))
        shutil.copy(HOOK, os.path.join(plugin, "scripts", "session-repo-rules.sh"))
        with open(os.path.join(plugin, "bin", "repo-rules"), "w") as f:
            f.write("#!/bin/bash\necho 'half a page'\necho 'a failure' >&2\nexit 3\n")
        os.chmod(os.path.join(plugin, "bin", "repo-rules"), 0o755)
        self.assertEqual(self.hook(script=os.path.join(plugin, "scripts", "session-repo-rules.sh")), "")
