"""test_wrap.py - kit wrap: Claude Code started by another program with the kit's flags and environment for the
project of the working folder, as the spec paseo-host says. Each test has a home folder of its own and a fake exec.
    python3 -m unittest discover -s tests"""
import json, os, unittest

from kit import cli
from kit.sessions import wrap
from kit.io import ROOT
from test_sessions import Home, Replaced, plan_flag

SDK = ["claude", "--output-format", "stream-json", "--permission-mode", "default"]


class Wrap(Home):
    def setUp(self):
        Home.setUp(self)
        self.web = self.folder("web")
        self.rules = os.path.join(ROOT, "content", "plugins", "agent-kit", "system-prompt.md")
        self.user({"version": 3, "session": {"system_prompt": self.rules, "agent": "dev"},
                   "projects": {"web": {"folder": self.web, "env": {"API_KEY": "s3cret-value"}}}})

    def wrapped(self, *keys, command=SDK, cwd=None):
        """(argv, env) of the exec"""
        with self.assertRaises(Replaced):
            wrap.wrap(self.io, list(keys) + ["--"] + list(command), cwd=cwd or self.web)
        (_, argv, env), = self.calls("exec")
        return argv, env

    def test_the_project_of_the_folder_gets_the_kit_s_flags(self):
        argv, env = self.wrapped()
        self.assertEqual(argv[:len(SDK)], SDK)
        # as kit start: the session is started as the agent of the role's plugin
        self.assertEqual(plan_flag(argv[len(SDK):], "--agent"), "dev:dev")
        self.assertIn("--plugin-dir", argv[len(SDK):])
        # a secret of the config reaches the session whole, not as the fingerprint a dry run shows
        self.assertEqual(env["API_KEY"], "s3cret-value")
        self.assertEqual(env["PATH"].split(":")[0], self.home + "/.local/bin")

    def test_the_program_s_own_flags_are_not_given_twice(self):
        argv, _ = self.wrapped(command=SDK + ["--model", "haiku", "--resume", "abc"])
        for flag in ("--permission-mode", "--model", "--resume"):
            self.assertEqual(argv.count(flag), 1, flag)
        self.assertEqual(plan_flag(argv, "--model"), "haiku")
        self.assertEqual(plan_flag(argv, "--permission-mode"), "default")
        for flag in ("--continue", "--name", "--remote-control", "--remote-control-session-name-prefix"):
            self.assertNotIn(flag, argv)

    def test_the_kit_s_model_when_the_program_gives_none(self):
        self.user({"version": 3, "projects": {"web": {"folder": self.web, "model": "sonnet"}}})
        argv, _ = self.wrapped()
        self.assertEqual(plan_flag(argv, "--model"), "sonnet")

    def test_nothing_is_written_and_no_session_is_made(self):
        self.wrapped()
        self.assertEqual(self.calls("tmux"), [])
        self.assertFalse(os.path.exists(self.io.sessions))
        self.assertEqual(self.io.out.getvalue(), "")

    def test_the_agent_named(self):
        argv, _ = self.wrapped("--agent", "toolsmith")
        self.assertEqual(plan_flag(argv, "--agent"), "toolsmith:toolsmith")

    def test_an_agent_that_is_none(self):
        self.assertEqual(wrap.wrap(self.io, ["--agent", "nobody", "--"] + SDK, cwd=self.web), 2)
        self.assertEqual(self.calls("exec"), [])
        self.assertIn("nobody", self.io.err.getvalue())

    def test_a_folder_that_is_no_project_starts_unchanged(self):
        other = self.folder("other")
        argv, env = self.wrapped(cwd=other)
        self.assertEqual(argv, SDK)
        self.assertNotIn("API_KEY", env)

    def test_no_config_starts_unchanged(self):
        os.remove(self.io.config)
        argv, _ = self.wrapped()
        self.assertEqual(argv, SDK)

    def test_a_config_that_cannot_be_read_starts_nothing(self):
        self.put(self.io.config, "{")
        self.assertEqual(wrap.wrap(self.io, ["--"] + SDK, cwd=self.web), 1)
        self.assertEqual(self.calls("exec"), [])

    def test_a_plan_that_fails_starts_nothing(self):
        self.user({"version": 3, "projects": {"web": {"folder": self.web, "compact_window": 5}}})
        self.assertEqual(wrap.wrap(self.io, ["--"] + SDK, cwd=self.web), 2)
        self.assertEqual(self.calls("exec"), [])
        self.assertIn("compact_window", self.io.err.getvalue())

    def test_one_settings_of_both(self):
        theirs = json.dumps({"env": {"A": "1"}, "alwaysThinkingEnabled": True})
        argv, _ = self.wrapped(command=SDK + ["--settings", theirs])
        self.assertEqual(argv.count("--settings"), 1)
        both = json.loads(plan_flag(argv, "--settings"))
        self.assertEqual(both["env"]["A"], "1")
        self.assertTrue(both["alwaysThinkingEnabled"])
        ours = json.loads(plan_flag(self.wrapped_again(), "--settings"))
        for key in ours:
            self.assertIn(key, both)
        for name in ours.get("env", {}):
            self.assertIn(name, both["env"])

    def test_the_program_s_value_where_both_name_a_key(self):
        self.user({"version": 3, "projects": {"web": {"folder": self.web, "env": {"A": "kit", "B": "kit"}}}})
        ours = json.loads(plan_flag(self.wrapped()[0], "--settings"))
        key = next(k for k, v in ours.items() if not isinstance(v, dict))
        self.io.calls.clear()
        theirs = {key: "theirs", "env": {"A": "theirs"}}
        argv, _ = self.wrapped(command=SDK + ["--settings=" + json.dumps(theirs)])
        both = json.loads(plan_flag(argv, "--settings"))
        self.assertEqual(both[key], "theirs")
        self.assertEqual(both["env"]["A"], "theirs")
        self.assertFalse(any(a.startswith("--settings=") for a in argv))

    def test_a_flag_given_with_its_value_in_one_word(self):
        self.user({"version": 3, "projects": {"web": {"folder": self.web, "model": "sonnet", "effort": "high"}}})
        argv, _ = self.wrapped(command=SDK + ["--model=haiku"])
        self.assertNotIn("--model", argv)
        self.assertEqual(plan_flag(argv, "--effort"), "high")

    def test_the_kit_s_switch_of_the_suggestions_stays(self):
        self.user({"version": 3, "projects": {"web": {"folder": self.web, "prompt_suggestions": False}}})
        argv, _ = self.wrapped()
        self.assertEqual(plan_flag(argv, "--prompt-suggestions"), "false")

    def wrapped_again(self):
        self.io.calls.clear()
        return self.wrapped()[0]

    def test_a_settings_file_of_the_program_is_kept_alone(self):
        argv, _ = self.wrapped(command=SDK + ["--settings", "/some/file.json"])
        self.assertEqual(argv.count("--settings"), 1)
        self.assertEqual(plan_flag(argv, "--settings"), "/some/file.json")
        self.assertIn("the kit's settings are left out", self.io.err.getvalue())

    def test_the_mcp_servers_go_as_a_text(self):
        servers = {"docs": {"type": "http", "url": "https://example.com/mcp"}}
        self.user({"version": 2, "projects": {"web": {"folder": self.web, "mcp_servers": servers}}})
        argv, _ = self.wrapped()
        self.assertEqual(json.loads(plan_flag(argv, "--mcp-config")), {"mcpServers": servers})
        self.assertFalse(os.path.exists(self.io.mcp_file("ab12")))

    def test_the_usage(self):
        for args in ([], ["claude"], ["--"], ["--model", "x", "--", "claude"], ["--agent", "--", "claude"]):
            self.assertEqual(wrap.wrap(self.io, args, cwd=self.web), 2, args)
        self.assertEqual(self.calls("exec"), [])

    def test_the_command_of_the_kit(self):
        with self.assertRaises(Replaced):
            cli.main(["wrap", "--"] + SDK, self.io)


if __name__ == "__main__":
    unittest.main()
