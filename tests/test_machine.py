"""test_machine.py - kit setup-files (kit/machine.py), as set-up and config.md say: the command ~/.local/bin/kit, the
PATH line of ~/.bashrc, the first config, the marks of Claude Code's first run and the user's fields in Claude Code's
files, the other keys kept, a link kept, a file that is not JSON left as it is, the log and the dry run. Each test has
a home folder of its own and a fake claude.
    python3 -m unittest discover -s tests"""
import json, os, stat, subprocess, unittest

from kit import config, machine, plan
from kit.io import ROOT
from test_sessions import FakeIo, Home, a_later_release


class Io(FakeIo):
    def __init__(self, home):
        FakeIo.__init__(self, home)
        self.version = "2.1.327"
        self.lingers, self.linger_works = True, False

    def linger(self):
        return "ada", self.lingers

    def enable_linger(self):
        self.calls.append(("enable_linger",))
        self.lingers = self.linger_works
        return 0 if self.linger_works else 1

    def claude_version(self):
        return self.version


class TheSetUpFiles(Home):
    def setUp(self):
        Home.setUp(self)
        self.io = Io(self.home)

    def run_(self, *args):
        return machine.setup_files(self.io, list(args))

    def json(self, path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_the_centre_s_unit_is_written_for_a_centre_and_taken_off(self):
        """centre-run, decisions 3 and 6: the unit and its link with --centre, and at each later set-up of a centre;
        --no-centre removes both and sets the field false; the centre's own folder is kept"""
        self.assertEqual(self.run_(), 0)
        self.assertFalse(os.path.lexists(self.io.centre_unit))
        self.assertEqual(self.run_("--centre"), 0)
        with open(self.io.centre_unit, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('ExecStart="%s" centre --wait 120\n' % self.io.command, text)
        self.assertIn("Restart=always\n", text)
        self.assertEqual(os.readlink(self.io.centre_unit_link), "../kit-centre.service")
        os.remove(self.io.centre_unit)
        self.assertEqual(self.run_(), 0)   # a centre by its field: the unit is back
        self.assertTrue(os.path.exists(self.io.centre_unit))
        before = tree(self.home)
        self.assertEqual(self.run_(), 0)
        self.assertEqual(tree(self.home), before)
        keys = os.path.join(self.io.conf, "centre", "hosts.json")
        self.put(keys, "{}\n")
        self.assertEqual(self.run_("--no-centre"), 0)
        self.assertFalse(os.path.lexists(self.io.centre_unit) or os.path.lexists(self.io.centre_unit_link))
        self.assertIs(self.json(self.io.config)["user"]["centre"], False)
        self.assertTrue(os.path.exists(keys))
        self.assertEqual(self.run_(), 0)
        self.assertFalse(os.path.lexists(self.io.centre_unit))
        self.assertEqual(self.run_("--centre", "--no-centre"), 2)

    def test_the_preparing_and_the_dry_run_write_no_centre_s_unit(self):
        self.assertEqual(self.run_("--prepare", "--centre"), 0)
        self.assertFalse(os.path.lexists(self.io.centre_unit))
        self.assertEqual(self.run_("--dry-run", "--centre"), 0)
        self.assertFalse(os.path.lexists(self.io.centre_unit))

    def test_a_first_set_up(self):
        self.assertEqual(self.run_(), 0)
        self.assertEqual(os.readlink(self.io.command), os.path.join(ROOT, "bin", "kit"))
        self.assertEqual(self.json(self.io.config), config.defaults())
        self.assertEqual(self.json(self.io.claude_state),
                         {"hasCompletedOnboarding": True, "lastOnboardingVersion": "2.1.327", "theme": "dark"})
        self.assertEqual(stat.S_IMODE(os.stat(self.io.claude_state).st_mode), 0o600)
        self.assertFalse(os.path.lexists(self.io.claude_settings))     # the connectors are each session's
        [record] = self.log()
        self.assertEqual(record["command"], "setup-files")
        kinds = [next(iter(c)) for c in record["changes"]]
        self.assertEqual(kinds, ["link", "append", "write", "link", "copy", "set"])
        with open(self.io.bashrc, encoding="utf-8") as f:
            self.assertEqual(f.read(), machine.BASHRC)
        umask = os.umask(0o22)
        os.umask(umask)
        self.assertEqual(stat.S_IMODE(os.stat(self.io.bashrc).st_mode), 0o644 & ~umask)
        self.assertEqual(self.io.out.getvalue().count("kit setup-files: "), 6)

    def test_a_description_of_the_machine_s_with_the_hard_window(self):
        """named with the edit as a step not done (exit 3, the files set all the same); its bytes are left. One
        without the field and one that cannot be read are not named"""
        agents = os.path.join(self.io.own, "agents")
        mine = self.put(os.path.join(agents, "mine.json"), '{"model": "opus", "context_window": 132000}\n')
        self.put(os.path.join(agents, "fine.json"), json.dumps({"model": "opus", "compact_window": 132000}))
        self.put(os.path.join(agents, "broken.json"), "{not json")
        edit = "%s.context_window is gone: compact_window in its place, with the same value" % mine
        for args in (["--dry-run"], []):
            self.io.err.truncate(0)
            self.io.err.seek(0)
            self.assertEqual(self.run_(*args), machine.NOT_DONE)
            said = [line for line in self.io.err.getvalue().splitlines() if "not done" in line]
            self.assertEqual(said, ["kit setup-files: not done: %s" % edit])
        self.assertEqual(os.readlink(self.io.command), os.path.join(ROOT, "bin", "kit"))
        self.assertEqual(self.log()[-1]["left"], [edit])
        with open(mine, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"model": "opus", "context_window": 132000}\n')
        os.remove(mine)
        self.assertEqual(self.run_(), 0)
        self.assertEqual(machine.left(self.io), [])

    def test_the_path_line_is_added_once_at_the_end(self):
        self.put(self.io.bashrc, "alias ll='ls -l'\n")
        self.run_()
        self.run_()
        with open(self.io.bashrc, encoding="utf-8") as f:
            self.assertEqual(f.read(), "alias ll='ls -l'\n" + machine.BASHRC)
        r = subprocess.run(["bash", "-c", 'source "$1"; echo "$PATH"', "-", self.io.bashrc], capture_output=True,
                           text=True, env={"PATH": "/usr/bin:/bin", "HOME": self.home})
        self.assertEqual(r.stdout.strip(), self.home + "/.local/bin:/usr/bin:/bin")

    def test_a_link_stays_a_link(self):
        target = self.put(os.path.join(self.home, "dotfiles", "settings.json"), json.dumps({"model": "opus"}))
        os.makedirs(os.path.dirname(self.io.claude_settings))
        os.symlink(target, self.io.claude_settings)
        self.put(self.io.config, json.dumps({"version": 4, "user": {"claude_ai_connectors": False}}))
        self.assertEqual(self.run_(), 0)
        self.assertTrue(os.path.islink(self.io.claude_settings))
        self.assertEqual(self.json(target), {"model": "opus", "disableClaudeAiConnectors": True})

    def test_the_command_runs_the_kit(self):
        self.run_()
        r = subprocess.run([self.io.command, "help"], capture_output=True, text=True,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("usage: kit COMMAND"))

    def test_a_second_set_up_changes_nothing(self):
        self.run_()
        self.assertEqual(self.run_(), 0)
        self.assertEqual(len(self.log()), 1)

    def test_the_other_keys_and_the_mode_are_kept(self):
        account = {"oauthAccount": {"emailAddress": "someone@example.com"}, "theme": "light", "numStartups": 7}
        self.put(self.io.claude_state, json.dumps(account))
        os.chmod(self.io.claude_state, 0o640)
        self.put(self.io.claude_settings, json.dumps({"model": "opus", "env": {"GH_TOKEN": "t0ken-value"}}))
        self.put(self.io.config, json.dumps({"version": 4, "user": {"claude_ai_connectors": False}}))
        self.assertEqual(self.run_(), 0)
        self.assertEqual(self.json(self.io.claude_state), dict(account, hasCompletedOnboarding=True,
                                                                 lastOnboardingVersion="2.1.327"))
        self.assertEqual(stat.S_IMODE(os.stat(self.io.claude_state).st_mode), 0o640)
        self.assertEqual(self.json(self.io.claude_settings),
                         {"model": "opus", "env": {"GH_TOKEN": "t0ken-value"}, "disableClaudeAiConnectors": True})
        with open(self.io.log_path, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("someone@example.com", text)    # the account's keys are not logged
        self.assertNotIn("t0ken-value", text)            # a token only as its fingerprint
        state, settings = [c for c in self.log()[0]["changes"] if "set" in c]
        self.assertEqual(state, {"set": {"hasCompletedOnboarding": True, "lastOnboardingVersion": "2.1.327"},
                                 "in": self.io.claude_state, "content": "the other keys kept"})
        self.assertEqual(settings["content"]["env"]["GH_TOKEN"], plan.fingerprint("t0ken-value"))

    def test_a_variable_of_the_user_s_settings_is_only_its_fingerprint(self):
        db = "postgres://kit:pa55word@db.example.org/web"
        self.put(self.io.claude_settings, json.dumps({"env": {"DATABASE_URL": db, "MCP_TIMEOUT": "9000"}}))
        self.put(self.io.config, json.dumps({"version": 4, "user": {"claude_ai_connectors": False}}))
        self.assertEqual(self.run_(), 0)
        with open(self.io.log_path, encoding="utf-8") as f:
            self.assertNotIn("pa55word", f.read())
        settings = [c for c in self.log()[0]["changes"] if c.get("in") == self.io.claude_settings]
        self.assertEqual(settings[0]["content"]["env"], {"DATABASE_URL": plan.fingerprint(db), "MCP_TIMEOUT": "9000"})
        self.assertEqual(self.json(self.io.claude_settings)["env"]["DATABASE_URL"], db)

    def test_a_variable_in_a_migration_s_record_is_only_its_fingerprint(self):
        db = "postgres://kit:pa55word@db.example.org/web"
        self.put(self.io.config, json.dumps({"version": 2, "profiles": {"p": {"env": {"DATABASE_URL": db}}},
                                             "agents": {"p": {}}}))
        self.assertEqual(self.run_("--dry-run"), 0)
        self.assertNotIn("pa55word", self.io.out.getvalue() + self.io.err.getvalue())
        self.assertEqual(self.run_(), 0)
        with open(self.io.log_path, encoding="utf-8") as f:
            self.assertNotIn("pa55word", f.read())
        moved = [c for c in self.log()[0]["changes"] if "migrate" in c][0]["changes"]
        self.assertIn({"drop": "profiles.p", "value": {"env": {"DATABASE_URL": plan.fingerprint(db)}}}, moved)
        self.assertEqual(self.json(self.io.config + ".v2")["profiles"]["p"]["env"]["DATABASE_URL"], db)

    def test_an_account_past_its_first_run_is_left(self):
        account = {"oauthAccount": {"emailAddress": "someone@example.com"},     # no theme: the default one stays
                   "hasCompletedOnboarding": True, "lastOnboardingVersion": "2.1.100"}
        self.put(self.io.claude_state, json.dumps(account))
        before = os.stat(self.io.claude_state).st_mtime_ns
        self.assertEqual(self.run_(), 0)
        self.assertEqual(self.json(self.io.claude_state), account)
        self.assertEqual(os.stat(self.io.claude_state).st_mtime_ns, before)
        self.assertFalse([c for c in self.log()[0]["changes"] if c.get("in") == self.io.claude_state])

    def test_a_file_that_is_not_json_is_left(self):
        self.put(self.io.config, json.dumps({"version": 4, "user": {"claude_ai_connectors": False}}))
        for text in ("{not json", "[1, 2]"):
            self.put(self.io.claude_settings, text)
            self.io.err.truncate(0)
            self.assertEqual(self.run_(), 0)
            with open(self.io.claude_settings, encoding="utf-8") as f:
                self.assertEqual(f.read(), text)
            self.assertIn('left as it is. Set by hand: "disableClaudeAiConnectors": true', self.io.err.getvalue())

    def test_the_user_wants_the_connectors(self):
        self.put(self.io.config, json.dumps({"user": {"claude_ai_connectors": True}}))
        self.assertEqual(self.run_(), 0)
        self.assertFalse(os.path.lexists(self.io.claude_settings))
        self.assertEqual(self.json(self.io.config), {"version": 5, "user": {"claude_ai_connectors": True}})

    def test_the_old_key_of_the_kit_is_taken_out(self):
        """a release before 4 wrote disableClaudeAiConnectors true for the whole user; it goes, the others stay"""
        self.put(self.io.config, json.dumps({"version": 3, "user": {"claude_ai_connectors": False}}))
        self.put(self.io.claude_settings, json.dumps({"model": "opus", "disableClaudeAiConnectors": True}))
        self.assertEqual(self.run_(), 0)
        self.assertEqual(self.json(self.io.claude_settings), {"model": "opus"})
        self.assertIn({"unset": ["disableClaudeAiConnectors"], "in": self.io.claude_settings,
                       "content": {"model": "opus"}}, self.log()[0]["changes"])
        self.assertEqual(self.run_(), 0)
        self.assertEqual(len(self.log()), 1)
        self.put(self.io.claude_settings, json.dumps({"disableClaudeAiConnectors": False}))   # the user's own
        self.assertEqual(self.run_(), 0)
        self.assertEqual(self.json(self.io.claude_settings), {"disableClaudeAiConnectors": False})

    def test_the_copy_of_an_older_release_is_migrated(self):
        self.put(self.io.config, json.dumps({"session": {"model": "haiku"}}))
        with a_later_release():
            self.assertEqual(self.run_("--dry-run"), 0)
            self.assertIn('would {"migrate": "%s"' % self.io.config, self.io.err.getvalue())
            self.assertEqual(self.json(self.io.config), {"session": {"model": "haiku"}})
            self.assertEqual(self.run_(), 0)
            self.assertEqual(self.run_(), 0)
        self.assertEqual(self.json(self.io.config), {"version": 2, "session": {"model": "sonnet"}})
        self.assertEqual(self.json(self.io.config + ".v1"), {"session": {"model": "haiku"}})
        changes = [c for r in self.log() for c in r["changes"] if "migrate" in c]
        self.assertEqual(changes, [{"migrate": self.io.config, "keep": self.io.config + ".v1",
                                    "changes": [{"version": 1, "to": 2},
                                                {"set": "session.model", "from": "haiku", "to": "sonnet"}]}])

    def test_the_unit_of_the_autostart(self):
        self.assertEqual(self.run_(), 0)
        with open(self.io.unit, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text, machine.unit_text(self.io.command))
        self.assertIn('ExecStart="%s" autostart\n' % self.io.command, text)
        self.assertIn("WantedBy=default.target\n", text)
        self.assertNotIn("User=", text)
        self.assertEqual(stat.S_IMODE(os.stat(self.io.unit).st_mode), 0o644)
        self.assertEqual(os.readlink(self.io.unit_link), "../kit-autostart.service")
        self.assertTrue(os.path.samefile(self.io.unit_link, self.io.unit))
        self.assertTrue(self.io.unit.startswith(os.path.join(self.home, ".local", "share", "systemd", "user")))
        self.assertNotIn("linger", self.io.err.getvalue())

    def test_the_unit_is_one_systemd_takes(self):
        if not any(os.access(os.path.join(d, "systemd-analyze"), os.X_OK) for d in ("/usr/bin", "/bin")):
            self.skipTest("no systemd-analyze")
        self.run_()
        folder = os.path.dirname(self.io.unit)
        runtime = os.path.join(self.home, "run")
        os.mkdir(runtime, 0o700)
        v = subprocess.run(["systemd-analyze", "--user", "verify", "--man=no", self.io.unit], capture_output=True,
                           encoding="utf-8", timeout=60,
                           env={"PATH": "/usr/bin:/bin", "SYSTEMD_LOG_LEVEL": "notice", "HOME": self.home,
                                "SYSTEMD_UNIT_PATH": folder + ":", "XDG_RUNTIME_DIR": runtime})
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        self.assertNotIn("kit-autostart", v.stderr)

    def test_a_link_of_the_owner_is_left(self):
        os.makedirs(os.path.dirname(self.io.unit_link))
        os.symlink("/dev/null", self.io.unit_link)
        self.assertEqual(self.run_(), 0)
        self.assertEqual(os.readlink(self.io.unit_link), "/dev/null")
        self.assertNotIn(self.io.unit_link, [c.get("link") for c in self.log()[0]["changes"]])

    def test_no_linger_and_the_old_unit_are_said(self):
        self.io.lingers = False
        old = os.path.join(self.home, *machine.OLD_UNIT)
        os.makedirs(os.path.dirname(old))
        os.symlink("../agent-kit-autostart.service", old)
        self.assertEqual(self.run_(), 0)
        self.assertIn("As root: loginctl enable-linger ada\n", self.io.err.getvalue())
        self.assertEqual(len([c for c in self.io.calls if c[0] == "enable_linger"]), 1)
        self.assertIn("systemctl --user disable agent-kit-autostart\n", self.io.err.getvalue())
        self.assertTrue(os.path.islink(old))

    def test_no_claude(self):
        self.io.version = None
        self.assertEqual(self.run_(), 0)
        self.assertFalse(os.path.lexists(self.io.claude_state))
        self.assertIn("Claude Code does not answer", self.io.err.getvalue())

    def test_prepare_writes_no_command_no_line_no_unit(self):
        self.assertEqual(self.run_("--prepare"), 0)
        for p in (self.io.command, self.io.bashrc, self.io.unit, self.io.unit_link):
            self.assertFalse(os.path.lexists(p), p)
        self.assertTrue(self.json(self.io.claude_state)["hasCompletedOnboarding"])
        self.assertTrue(os.path.exists(self.io.config))

    def test_a_dry_run_changes_nothing(self):
        self.assertEqual(self.run_("--dry-run"), 0)
        self.assertEqual(os.listdir(self.home), [])
        err = self.io.err.getvalue()
        for what in ('"link"', '"append"', '"copy"', self.io.claude_state):
            self.assertIn(what, err)

    def test_a_wrong_config_or_key(self):
        self.put(self.io.config, json.dumps({"user": {"claude_ai_connectors": "no"}}))
        self.assertEqual(self.run_(), 2)
        self.assertFalse(os.path.lexists(self.io.command))
        self.assertIn("error", self.log()[0])
        self.assertEqual(self.run_("--force"), 2)
        self.assertIn("kit setup-files: unknown option --force", self.io.err.getvalue())

    def test_the_old_written_command_is_kept_beside_the_link(self):
        old = self.put(self.io.command, "#!/usr/bin/env bash\nexec python3 -I /old/kit/__main__.py \"$@\"\n")
        self.assertEqual(self.run_(), 0)
        self.assertTrue(os.path.islink(self.io.command))
        with open(old + machine.OLD_COMMAND, encoding="utf-8") as f:
            self.assertIn("/old/kit/__main__.py", f.read())
        self.assertEqual(self.run_(), 0)
        self.assertEqual(len(self.log()), 1)

    def test_a_link_to_another_clone_is_moved(self):
        os.makedirs(os.path.dirname(self.io.command))
        os.symlink("/gone/bin/kit", self.io.command)
        self.assertEqual(self.run_(), 0)
        self.assertEqual(os.readlink(self.io.command), os.path.join(ROOT, "bin", "kit"))
        self.assertFalse(os.path.lexists(self.io.command + machine.OLD_COMMAND))

    def test_bin_kit_runs_from_a_clone_in_any_folder(self):
        r = subprocess.run([os.path.join(ROOT, "bin", "kit"), "help"], capture_output=True, text=True,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("usage: kit COMMAND"))


def tree(home):
    """{path: the file's text or the link's target} of every file and link under home"""
    out = {}
    for top, dirs, names in os.walk(home):
        for n in names + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            p = os.path.join(top, n)
            if os.path.islink(p):
                out[p] = "-> " + os.readlink(p)
            else:
                with open(p, encoding="utf-8", errors="replace") as f:
                    out[p] = f.read()
    return out


class TheRemoval(Home):
    def setUp(self):
        Home.setUp(self)
        self.io = Io(self.home)

    def remove(self, *args):
        from kit.sessions import tmux
        return machine.remove(self.io, ["--remove"] + list(args), tmux.sessions)

    def test_linger_is_tried_as_the_user_first(self):
        self.io.lingers, self.io.linger_works = False, True
        self.assertEqual(machine.setup_files(self.io, []), 0)
        self.assertNotIn("As root", self.io.err.getvalue())
        self.assertIn({"linger": "ada", "by": "loginctl enable-linger"}, self.log()[0]["changes"])

    def test_install_then_remove_leaves_the_home_as_before_but_the_kit_s_data(self):
        self.put(self.io.bashrc, "alias ll='ls -l'\n")
        before = tree(self.home)
        self.assertEqual(machine.setup_files(self.io, []), 0)
        self.assertTrue(os.path.islink(self.io.command))
        self.assertEqual(self.remove(), 0)
        after = tree(self.home)
        kept = (self.io.conf, self.io.claude_state, self.io.claude_settings)
        self.assertEqual({p: t for p, t in after.items() if not p.startswith(kept)}, before)
        self.assertFalse(os.path.lexists(self.io.command))
        self.assertTrue(os.path.exists(self.io.config))
        self.io.out.truncate(0)
        self.assertEqual(self.remove(), 0)
        self.assertIn("nothing of installation was there", self.io.out.getvalue())
        self.assertEqual(tree(self.home), after)

    def test_the_running_sessions_are_stopped_first_and_named(self):
        machine.setup_files(self.io, [])
        self.io.listed = "ab12 web\ncd34 api\n"
        self.assertEqual(self.remove(), 0)
        kills = [c[1] for c in self.io.calls if c[0] == "tmux" and c[1][0] == "kill-session"]
        self.assertEqual(kills, [["kill-session", "-t", "=ab12"], ["kill-session", "-t", "=cd34"]])
        self.assertIn("stopped the session ab12 of web; its conversation is kept", self.io.out.getvalue())
        kinds = [next(iter(c)) for c in self.log()[-1]["changes"]]
        self.assertEqual(kinds[:2], ["stopped", "stopped"])

    def test_a_command_that_is_not_the_kit_s_link_is_kept(self):
        self.put(self.io.command, "#!/bin/sh\n")
        self.assertEqual(self.remove(), 0)
        self.assertTrue(os.path.isfile(self.io.command))

    def test_a_session_gone_meanwhile_does_not_stop_the_removal(self):
        machine.setup_files(self.io, [])
        self.io.listed = "ab12 web\n"
        self.io.answers["kill-session"] = (1, "", "can't find session: ab12")
        self.assertEqual(self.remove(), 0)
        self.assertFalse(os.path.lexists(self.io.command))

    def test_the_centre_s_unit_goes_with_the_installation(self):
        self.assertEqual(machine.setup_files(self.io, ["--centre"]), 0)
        self.assertEqual(self.remove(), 0)
        self.assertIn("systemctl --user stop kit-centre\n", self.io.out.getvalue())
        self.assertFalse(os.path.lexists(self.io.centre_unit) or os.path.lexists(self.io.centre_unit_link))

    def test_the_preparing_never_tries_linger(self):
        self.io.lingers = False
        self.assertEqual(machine.setup_files(self.io, ["--prepare"]), 0)
        self.assertNotIn(("enable_linger",), self.io.calls)

    def test_the_dry_run_changes_nothing(self):
        machine.setup_files(self.io, [])
        before = tree(self.home)
        self.assertEqual(self.remove("--dry-run"), 0)
        self.assertEqual(tree(self.home), before)
        self.assertIn("would", self.io.err.getvalue())


if __name__ == "__main__":
    unittest.main()
