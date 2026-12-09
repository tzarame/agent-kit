"""test_hosts.py - past-sessions, decisions 8 to 10: on the machine that is the control centre (the user's field centre,
kit setup --centre), kit list and kit start with no project show the sessions of the centre's hosts beside this
machine's; one of a host is opened there, or brought back there and opened, the centre's own way. The hosts are fakes
of the io; the centre's own code (agents.sessions, reach.terminal, incus.terminal) is run as it is.
    python3 -m unittest discover -s tests"""
import io as textio, json, os, signal, subprocess, sys, tempfile, textwrap, threading, time, unittest
from unittest import mock

import test_sessions
from kit import config
from kit.io import ROOT
from kit.sessions import hosts, past, start, tmux

sys.path.insert(0, os.path.join(ROOT, "centre"))
import agents, incus, reach   # noqa: E402

ENDED = "2026-01-02T10:15:00+00:00"


def listed(running=(), ended=()):
    """the answer of a host whose kit printed kit list --json"""
    return {"ok": True, "done": True, "return": 0, "output": json.dumps({
        "running": [{"id": i, "project": p, "agent": a} for i, p, a in running],
        "ended": [{"id": i, "project": p, "agent": a, "ended": e, "words": w} for i, p, a, e, w in ended]}) + "\n"}


class TheCentre(test_sessions.Home):
    begun, chat, killed = test_sessions.ThePast.begun, test_sessions.ThePast.chat, test_sessions.ThePast.killed
    words = test_sessions.ThePast.words

    def setUp(self):
        test_sessions.Home.setUp(self)
        self.user({"version": config.defaults()["version"], "user": {"centre": True}})
        self.hosts = [{"name": "s1", "access": "ssh", "address": "192.0.2.7", "user": "dev", "port": 2222,
                       "jump": "gw@192.0.2.1", "provider": "", "url": "", "project": ""},
                      {"name": "me", "access": "local", "address": "", "user": "", "port": 0, "jump": "",
                       "provider": "", "url": "", "project": ""},
                      {"name": "h1", "access": "", "address": "", "user": "", "port": 0, "jump": "",
                       "provider": "incus", "url": "https://192.0.2.9:8443", "project": "default"}]
        self.answers = {("s1", None): listed([("ef56", "site", "dev")],
                                             [("gh78", "site", None, ENDED, "add the \x1b[2Jpage")]),
                        ("h1", "m1"): listed([("ij90", "api", "qa")])}
        self.machines = {"ok": True, "machines": ["m1"]}
        self.asked, self.attach = [], (0, None)
        self.io.centre_hosts = lambda: list(self.hosts)
        self.io.on_host = self.on_host
        self.io.host_machines = lambda host, seconds: self.asked.append(("machines", host["name"])) or self.machines
        self.io.attach_host = lambda host, machine, sid: self.asked.append(("attach", host["name"], machine, sid)) \
            or self.attach

    def on_host(self, host, machine, script, seconds, tail):
        self.asked.append(("run", host["name"], machine, script, seconds <= hosts.WAIT, tail))
        got = self.answers.get((host["name"], machine), {"ok": False, "error": "no way to %s" % host["name"]})
        return got(script) if callable(got) else got

    def here_too(self):
        """this machine: ab12 running, cd34 ended"""
        self.begun("ab12")
        self.begun("cd34", said="write the tests")
        self.killed("cd34")
        self.io.listed = "ab12 web\n"

    # the field

    def test_a_kit_before_the_field_refuses_it_by_its_name(self):
        """the owner's word on the review: no version step; a kit that does not know the field names it"""
        self.user({"version": config.defaults()["version"], "user": {"centre": False}})
        kit = config.defaults()
        with mock.patch.dict(config.USER):
            del config.USER["centre"]
            with self.assertRaises(config.ConfigError) as e:
                config.user_fields(kit, config.read(self.io.config, kit)[0])
        self.assertIn("user.centre: a field the kit does not know", str(e.exception))

    def test_the_hosts_are_asked_only_on_the_centre(self):
        self.user({"version": config.defaults()["version"]})
        self.io.centre_hosts = mock.Mock(side_effect=AssertionError("asked"))
        self.here_too()
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertTrue(self.io.out.getvalue().startswith("ID     PROJECT\nab12   web\n"))
        self.assertFalse(hosts.on(self.io))
        self.user({"version": config.defaults()["version"], "user": {"centre": "yes"}})   # not a field the kit takes
        self.assertFalse(hosts.on(self.io))
        os.remove(self.io.config)
        self.assertFalse(hosts.on(self.io))

    def test_kit_setup_files_centre_sets_the_field_and_keeps_the_rest(self):
        from kit import machine
        self.user({"version": config.defaults()["version"], "user": {"claude_ai_connectors": False},
                   "projects": {"web": {}}})
        self.io.claude_version = lambda: None
        self.io.linger = lambda: ("me", True)
        self.assertEqual(machine.setup_files(self.io, ["--dry-run", "--centre"]), 0)
        self.assertFalse(hosts.on(self.io))
        self.assertIn('"centre": true', self.io.err.getvalue())
        self.assertEqual(machine.setup_files(self.io, ["--centre"]), 0)
        doc = config.read_json(self.io.config)
        self.assertEqual((doc["user"], doc["projects"]), ({"claude_ai_connectors": False, "centre": True}, {"web": {}}))
        self.assertTrue(hosts.on(self.io))
        done = [c for r in self.log() if r.get("command") == "setup-files" for c in r.get("changes", [])
                if c.get("in") == self.io.config]
        self.assertEqual(len(done), 1)
        self.assertEqual(machine.setup_files(self.io, ["--centre"]), 0)   # a second run changes nothing
        self.assertEqual(len([c for r in self.log() if r.get("command") == "setup-files"
                              for c in r.get("changes", []) if c.get("in") == self.io.config]), 1)

    # kit list

    def test_kit_list_on_the_centre(self):
        self.here_too()
        self.hosts.append(dict(self.hosts[0], name="s2", address="192.0.2.8"))   # no answer there: no way
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        out = self.io.out.getvalue().splitlines()
        cut = out.index("")
        self.assertEqual([line.split() for line in out[:cut]],
                         [["MACHINE", "ID", "PROJECT", "AGENT"], ["here", "ab12", "web", "-"],
                          ["s1", "ef56", "site", "dev"], ["h1/m1", "ij90", "api", "qa"],
                          ["open", "one:", "kit", "attach", "ID;", "one", "of", "another", "machine:", "kit", "start,",
                           "then", "its", "number"]])
        ended = out[cut + 1:out.index("", cut + 1)]
        self.assertEqual(ended[0], "ended, the newest first:")
        self.assertEqual(ended[1].split(), ["MACHINE", "ID", "PROJECT", "AGENT", "ENDED", "FIRST", "WORDS"])
        self.assertEqual(ended[2].split()[:4], ["here", "cd34", "web", "-"])          # now: newer than s1's
        self.assertEqual(ended[3].split()[:4] + ended[3].split()[-3:], ["s1", "gh78", "site", "-", "add", "the", "[2Jpage"])
        self.assertNotIn("\x1b", self.io.out.getvalue())
        self.assertTrue(ended[4].startswith("bring one back with its conversation: kit restart ID; one of another"))
        self.assertEqual(out[out.index("not read:") + 1:], ["s2: no way to s2"])
        runs = [a for a in self.asked if a[0] == "run"]
        self.assertEqual(sorted((a[1], a[2]) for a in runs), [("h1", "m1"), ("s1", None), ("s2", None)])
        self.assertTrue(all(a[3] == agents.LIST and a[4] and a[5] == agents.LIST_TAIL for a in runs))
        self.assertNotIn("me", [a[1] for a in self.asked])                            # local: this machine

    def test_an_ended_row_of_a_long_project_keeps_its_first_words(self):
        """as on any machine (ThePast): an ended row shows 24 characters of a project, so its first words show; a
        running row and kit start's running rows have the whole name"""
        long = "site-" + "n" * 85                  # a session's project as the centre takes it: 100 at most
        self.answers[("s1", None)] = listed([("ef56", long, "dev")], [("gh78", long, None, ENDED, "add the page")])
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        out = self.io.out.getvalue().splitlines()
        self.assertIn(["s1", "ef56", long], [line.split()[:3] for line in out])   # the 80 columns cut its agent
        row = next(line for line in out if line.startswith("s1") and "gh78" in line)
        self.assertEqual(row.split()[2], "site-" + "n" * 18 + "…")
        self.assertEqual(row.split()[-3:], ["add", "the", "page"])
        self.io.out = textio.StringIO()
        self.assertEqual(start.start(self.io, []), 2)                       # no terminal: the list
        rows = [line.split() for line in self.io.out.getvalue().splitlines()]
        self.assertEqual([r[2] for r in rows if r[1] in ("ef56", "gh78")], [long, "site-" + "n" * 18 + "…"])

    def test_a_host_that_does_not_answer_in_time(self):
        gate = threading.Event()
        self.answers[("s1", None)] = lambda script: gate.wait(5) and listed()
        with mock.patch.object(hosts, "WAIT", 0.3):
            began = time.monotonic()
            self.assertEqual(tmux.list_sessions(self.io, []), 0)
            took = time.monotonic() - began
        gate.set()
        self.assertLess(took, 2)
        out = self.io.out.getvalue().splitlines()
        self.assertIn("s1: no answer in 0.3 seconds", out)
        self.assertIn("h1/m1", self.io.out.getvalue())

    def test_a_host_whose_own_timeout_ended_it(self):
        """measured on the staging: the ssh's own timeout (the whole seconds left) ends before the hosts' time, and its
        answer says it in its own words; the line is the same as for a host that did not answer at all"""
        given = []

        def slow(host, machine, script, seconds, tail):
            given.append(seconds)
            time.sleep(seconds)
            return {"ok": False, "error": "no end after %d seconds" % seconds}
        self.io.on_host = slow
        self.machines = {"ok": False, "error": "Incus did not answer: ConnectionRefusedError"}
        with mock.patch.object(hosts, "WAIT", 1.5):
            began = time.monotonic()
            self.assertEqual(tmux.list_sessions(self.io, []), 0)
            took = time.monotonic() - began
        out = self.io.out.getvalue().splitlines()
        self.assertIn("s1: no answer in 1.5 seconds", out)
        self.assertIn("h1: Incus did not answer: ConnectionRefusedError", out)
        self.assertNotIn("no end after", self.io.out.getvalue())
        self.assertEqual(len(given), 1)
        self.assertGreater(given[0], 1.4)     # the whole time the line names, not its whole seconds
        self.assertLess(took, 1.5 + hosts.GRACE + 0.3)

    def test_many_hosts_that_hang_end_the_list_in_its_time(self):
        """one end for all the asks: eight hosts that never answer take WAIT + GRACE, not GRACE more for each"""
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.hosts = [dict(self.hosts[0], name="s%d" % n) for n in range(8)] + self.hosts[1:]
        self.io.on_host = lambda host, machine, script, seconds, tail: gate.wait(30) and {}
        self.io.host_machines = lambda host, seconds: gate.wait(30) and {}
        with mock.patch.object(hosts, "WAIT", 0.5):
            began = time.monotonic()
            self.assertEqual(tmux.list_sessions(self.io, []), 0)
            took = time.monotonic() - began
        self.assertLess(took, 0.5 + hosts.GRACE + 0.4)
        out = self.io.out.getvalue().splitlines()
        self.assertEqual([line for line in out if "no answer" in line],
                         ["s%d: no answer in 0.5 seconds" % n for n in range(8)] + ["h1: no answer in 0.5 seconds"])

    def hung_ssh(self, mark):
        """an ssh that hangs (CENTRE_SSH), its processes named MARK and ended after the test whatever it found: with a
        jump's ProxyCommand it starts that command beside itself, as ssh does, and it hangs as well"""
        fake = os.path.join(self.home, "bin", "ssh")
        os.makedirs(os.path.dirname(fake))
        with open(fake, "w") as f:
            f.write("#!/bin/bash\nfor a in \"$@\"; do\n  case $a in ProxyCommand=*) c=${a#ProxyCommand=}; "
                    "bash -c \"${c//%%h/192.0.2.7}\" </dev/null >/dev/null 2>&1 & ;; esac\ndone\n"
                    "exec -a %s sleep 30\n" % mark)
        os.chmod(fake, 0o755)
        self.addCleanup(subprocess.run, ["pkill", "-f", mark])
        key = os.path.join(self.home, ".config", "agent-kit", "centre", "ssh", "id_ed25519")
        os.makedirs(os.path.dirname(key))
        open(key, "w").close()
        return fake

    def count(self, mark):
        return len(subprocess.run(["pgrep", "-f", mark], capture_output=True, text=True).stdout.split())

    def test_no_ssh_is_left_after_the_list(self):
        """a real ask through reach.run to an ssh that hangs: killed by its own timeout before the list ends. A guard
        against a regression: the code before its own process group passed it too; the jump's case proves the fix"""
        mark = "kit-hung-ssh-%d" % os.getpid()
        fake = self.hung_ssh(mark)
        del self.io.on_host                                   # the kit's own: reach.run, a process each
        self.hosts = [dict(self.hosts[0], name="s%d" % n, jump="") for n in range(3)]
        with mock.patch.dict(os.environ, {"CENTRE_SSH": fake}), mock.patch.object(hosts, "WAIT", 1):
            self.assertEqual(tmux.list_sessions(self.io, []), 0)
            self.assertEqual(self.count(mark), 0)
        self.assertIn("s0: no answer in 1 seconds", self.io.out.getvalue().splitlines())

    def test_no_ssh_of_a_jump_is_left_after_the_list(self):
        """the ssh that the jump's ProxyCommand started is ended with its ssh: a kill of the ssh alone left it to its
        ConnectTimeout (seen with a jump host that does not answer)"""
        mark = "kit-hung-jump-%d" % os.getpid()
        fake = self.hung_ssh(mark)
        del self.io.on_host
        self.hosts = [dict(self.hosts[0], name="s%d" % n) for n in range(2)]   # each through gw@192.0.2.1
        with mock.patch.dict(os.environ, {"CENTRE_SSH": fake}), mock.patch.object(hosts, "WAIT", 1):
            self.assertEqual(tmux.list_sessions(self.io, []), 0)
            self.assertEqual(self.count(mark), 0)
        self.assertIn("s1: no answer in 1 seconds", self.io.out.getvalue().splitlines())

    def test_no_ssh_is_left_when_the_program_is_left(self):
        """Ctrl-C while the asks run in their threads: in their own process groups the terminal's signal no longer
        reaches them, and the end of the program ends them"""
        mark = "kit-left-ssh-%d" % os.getpid()
        fake = self.hung_ssh(mark)
        code = textwrap.dedent("""
            import os, subprocess, sys, threading, time
            sys.path.insert(0, sys.argv[1])
            import reach
            host = {"name": "s1", "access": "ssh", "address": "192.0.2.7", "user": "dev", "port": 0,
                    "jump": "gw@192.0.2.1"}
            threading.Thread(target=reach.run, args=(sys.argv[2], host, "true", 30), daemon=True).start()
            time.sleep(1)
            found = subprocess.run(["pgrep", "-f", os.environ["MARK"]], capture_output=True, text=True).stdout
            print(len(found.split()))
            raise KeyboardInterrupt""")
        p = subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "centre"), self.home],
                           env=dict(os.environ, CENTRE_SSH=fake, MARK=mark), capture_output=True, text=True, timeout=20)
        # Python ends itself by SIGINT after its exit's work (atexit): the ssh and its jump's ran, then none
        self.assertEqual((p.returncode, p.stdout), (-2, "2\n"), p.stderr)
        self.assertIn("KeyboardInterrupt", p.stderr)
        self.assertEqual(self.count(mark), 0)

    def test_a_signal_ends_kit_list_and_its_asks(self):
        """the kit's own kit list asking a host that hangs behind a jump: the terminal closed (SIGHUP), `timeout kit
        list` (SIGTERM) and Ctrl-C end it with 128 + the signal and no traceback, and no ssh of it is left"""
        mark = "kit-signal-ssh-%d" % os.getpid()
        fake = self.hung_ssh(mark)
        with open(os.path.join(self.io.conf, "centre", "hosts.json"), "w") as f:
            json.dump(self.hosts[:1], f)
        env = {"PATH": os.environ["PATH"], "HOME": self.home, "LANG": "C.UTF-8", "CENTRE_SSH": fake,
               "TMUX_TMPDIR": os.path.join(self.home, "tmux")}
        os.mkdir(env["TMUX_TMPDIR"])
        # one signal; then two back to back, the second while the first ends the asks: ignored, no hang, no traceback.
        # Two Ctrl-C failed on the code before (a traceback, -2); SIGTERM then SIGHUP is a guard: end_all's locked
        # window is too short for the second to land in it here
        for sigs in ((signal.SIGHUP,), (signal.SIGTERM,), (signal.SIGINT,), (signal.SIGTERM, signal.SIGHUP),
                     (signal.SIGINT, signal.SIGINT)):
            with self.subTest(sigs=[s.name for s in sigs]):
                p = subprocess.Popen([os.path.join(ROOT, "bin", "kit"), "list"], env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True)
                self.addCleanup(p.kill)
                began = time.monotonic()
                while self.count(mark) < 2 and time.monotonic() - began < 4:   # the ssh and its jump's
                    time.sleep(0.05)
                self.assertEqual(self.count(mark), 2)
                for n, sig in enumerate(sigs):
                    time.sleep(0.005 * n)
                    p.send_signal(sig)
                out, err = p.communicate(timeout=10)
                left = self.count(mark)
                subprocess.run(["pkill", "-f", mark])   # none, or the next signal would find them
                self.assertIn(p.returncode, [128 + s for s in sigs])
                self.assertEqual((err, left), ("", 0))

    def test_the_ask_of_kit_list_in_an_incus_machine_has_its_deadline(self):
        del self.io.on_host
        with mock.patch.object(incus, "run_as_user", lambda *a, **k: k):
            self.assertEqual(self.io.on_host(self.hosts[2], "m1", agents.LIST, 2, 100), {"deadline": True})

    def test_the_machines_of_an_incus_are_not_asked_with_less_than_a_second_left(self):
        def listing(host, seconds):
            time.sleep(1.2)
            return {"ok": True, "machines": ["m1"]}
        self.io.host_machines = listing
        with mock.patch.object(hosts, "WAIT", 1.5):
            self.assertEqual(tmux.list_sessions(self.io, []), 0)
        self.assertNotIn(("h1", "m1"), [(a[1], a[2]) for a in self.asked if a[0] == "run"])
        self.assertIn("h1/m1: no answer in 1.5 seconds", self.io.out.getvalue().splitlines())

    def test_what_a_host_says_that_is_not_a_list(self):
        self.machines = {"ok": False, "error": "the Incus did not answer"}
        self.answers[("s1", None)] = {"ok": True, "done": True, "return": agents.NO_KIT, "output": "x"}
        self.assertEqual(tmux.list_sessions(self.io, []), 0)
        out = self.io.out.getvalue()
        self.assertIn("not read:\ns1: the kit is not on the machine\nh1: the Incus did not answer\n", out)
        self.assertTrue(out.startswith("no session is running; start one: kit start PROJECT\n"))

    def test_a_kit_before_past_sessions_gives_its_running_ones(self):
        self.answers[("s1", None)] = {"ok": True, "done": True, "return": 0,
                                      "output": "ID     PROJECT\nef56   site\nopen one: kit attach ID\n"}
        rows, lines = hosts.gather(self.io)
        self.assertEqual([(r["machine"], r["id"], r["project"], r["agent"], r["state"]) for r in rows],
                         [("s1", "ef56", "site", None, "running"), ("h1/m1", "ij90", "api", "qa", "running")])
        self.assertEqual(lines, [])

    def test_a_host_s_values_are_checked(self):
        self.answers[("s1", None)] = listed([("ef56", "site", "dev"), ("EF56", "x", None), ("ab12", "a b", None),
                                             ("cd34", "ok", "bad agent")],
                                            [("gh78", "site", None, "yesterday", "x"), ("ij90", "site", None, ENDED, 7)])
        rows, _ = hosts.gather(self.io)
        self.assertEqual([(r["id"], r["project"], r["agent"], r["words"]) for r in rows if r["machine"] == "s1"],
                         [("ef56", "site", "dev", ""), ("cd34", "ok", None, ""), ("ij90", "site", None, "")])

    def test_kit_list_json_is_this_machine_s_only(self):
        self.io.centre_hosts = mock.Mock(side_effect=AssertionError("asked"))
        self.here_too()
        self.assertEqual(tmux.list_sessions(self.io, ["--json"]), 0)
        doc = json.loads(self.io.out.getvalue())
        self.assertEqual(([r["id"] for r in doc["running"]], [r["id"] for r in doc["ended"]]), (["ab12"], ["cd34"]))

    # kit start with no project

    def test_no_terminal(self):
        self.here_too()
        self.hosts.append(dict(self.hosts[0], name="s2"))
        self.assertEqual(start.start(self.io, []), 2)
        out = self.io.out.getvalue().splitlines()
        self.assertEqual(out[0].split(), ["MACHINE", "ID", "PROJECT", "AGENT", "STATE", "FIRST", "WORDS"])
        self.assertEqual([line.split()[:2] for line in out[1:6]],
                         [["here", "ab12"], ["s1", "ef56"], ["h1/m1", "ij90"], ["here", "cd34"], ["s1", "gh78"]])
        self.assertEqual(out[6:], ["not read:", "s2: no way to s2"])
        self.assertIn("kit start PROJECT", self.io.err.getvalue())
        self.assertNotIn("attach", [a[0] for a in self.asked])

    def chosen(self, n):
        self.here_too()
        self.io.terminal, self.io.inp = True, textio.StringIO("%d\n" % n)
        return start.start(self.io, [])

    def test_a_running_session_of_a_host_is_opened_there(self):
        self.assertEqual(self.chosen(3), 0)
        self.assertIn(["3", "h1/m1", "ij90"], [line.split()[:3] for line in self.io.out.getvalue().splitlines()])
        self.assertEqual(self.asked[-1], ("attach", "h1", "m1", "ij90"))
        self.assertEqual(self.words("new-session") + self.calls("exec"), [])

    def test_an_ended_session_of_a_host_is_brought_back_there_and_opened(self):
        self.answers[("s1", None)] = lambda script: listed(
            [("ef56", "site", "dev")], [("gh78", "site", None, ENDED, "add the page")]) if script == agents.LIST \
            else {"ok": True, "done": True, "return": 0, "output": "brought back gh78\n"}
        self.assertEqual(self.chosen(5), 0)
        restart = [a for a in self.asked if a[0] == "run" and a[3] != agents.LIST]
        self.assertEqual([(a[1], a[2], a[3]) for a in restart], [("s1", None, agents.RESTART % "gh78")])
        self.assertEqual(self.asked[-1], ("attach", "s1", None, "gh78"))
        self.assertIn("kit restart gh78 on s1...", self.io.out.getvalue())

    def test_a_bring_back_the_host_refused(self):
        self.answers[("s1", None)] = lambda script: listed(
            [], [("gh78", "site", None, ENDED, "add the page")]) if script == agents.LIST \
            else {"ok": True, "done": True, "return": 1, "output": "kit restart: the conversation of gh78 is gone\n"}
        self.assertEqual(self.chosen(4), 1)
        self.assertIn("gh78 on s1 is not brought back: kit restart: the conversation of gh78 is gone",
                      self.io.err.getvalue())
        self.assertNotIn("attach", [a[0] for a in self.asked])

    def test_an_attach_that_cannot_run(self):
        self.attach = (None, "the Incus client (incus) is not on this machine; inside the machine: kit attach ij90")
        self.assertEqual(self.chosen(3), 1)
        self.assertIn("ij90 on h1/m1 is not opened: the Incus client", self.io.err.getvalue())

    def test_this_machine_s_rows_as_before(self):
        self.here_too()
        self.io.terminal, self.io.inp = True, textio.StringIO("1\n")
        with self.assertRaises(test_sessions.Replaced):
            start.start(self.io, [])
        self.assertEqual(self.calls("exec")[0][1], ["tmux", "attach-session", "-t", "=ab12"])


class TheCentresWays(unittest.TestCase):
    """the centre's own code the kit uses on the centre: the list read by --json, the terminal over SSH and Incus"""

    def test_kit_start_says_where_the_key_went(self):
        from kit import plan
        with self.assertRaises(plan.PlanError) as e:
            plan.parse_start(["web", "--centre"])
        self.assertEqual(str(e.exception), "kit start: --centre is gone; a key of the set-up now: kit setup --centre "
                                           "makes this machine the control centre")

    def test_the_list_by_json_and_the_text_of_an_older_kit(self):
        seen = []
        got = agents.sessions(lambda script, tail: seen.append((script, tail)) or listed(
            [("ab12", "web", None)], [("cd34", "web", "qa", ENDED, "fix it")]))
        self.assertEqual(seen, [(agents.LIST, agents.LIST_TAIL)])
        self.assertIn(" list --json </dev/null 2>/dev/null || ", agents.LIST)
        self.assertEqual(got, {"ok": True, "kit": True, "sessions": [{"id": "ab12", "project": "web", "agent": None}],
                               "ended": [{"id": "cd34", "project": "web", "agent": "qa", "ended": ENDED,
                                          "words": "fix it"}]})
        old = agents.sessions(lambda script, tail: {"ok": True, "return": 0, "output": "ID     PROJECT\nab12   web\n"})
        self.assertEqual((old["sessions"], old["ended"]), ([{"id": "ab12", "project": "web", "agent": None}], []))

    def test_the_terminal_over_ssh_goes_through_the_jump(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, ".config", "agent-kit", "centre", "ssh"))
            for n in ("id_ed25519", "id_ed25519.pub"):
                open(os.path.join(home, ".config", "agent-kit", "centre", "ssh", n), "w").close()
            host = {"name": "s1", "access": "ssh", "address": "192.0.2.7", "user": "dev", "port": 2222,
                    "jump": "gw@192.0.2.1:2200"}
            argv = reach.terminal(home, host, ".agent-kit/bin/kit attach ab12")
            self.assertEqual(argv[1], "-t")
            self.assertEqual(argv[-4:], ["2222", "dev@192.0.2.7", "--", ".agent-kit/bin/kit attach ab12"])
            self.assertTrue(any(a.startswith("ProxyCommand=") and "-W '[%h]:%p' gw@192.0.2.1" in a and "-p 2200" in a
                                for a in argv))
            self.assertIn("BatchMode=yes", argv)
            self.assertIn("-F", argv)
            with self.assertRaises(Exception):
                reach.terminal(home, dict(host, access="local"), "x")

    OP = "5ecec735-0000-4000-8000-000000000001"

    def incus_answers(self, seen, running=0.2, log=0.0):
        """a fake Incus (incus.OPEN): the POST begins the operation; a read of it says it still runs, after RUNNING
        seconds, or with RUNNING None that it ended with a log, which is read after LOG seconds"""
        def fake(req, ctx, timeout):
            what = "exec" if req.get_method() == "POST" else "log" if "/logs/" in req.full_url else "operation"
            seen.append((req.get_method(), what, timeout))
            if what == "exec":
                return json.dumps({"metadata": {"id": self.OP}}).encode()
            if what == "log":
                time.sleep(min(log, timeout))
                if log >= timeout:
                    raise TimeoutError("timed out")
                return b"the output\n"
            if running is not None:
                time.sleep(running)
                return json.dumps({"metadata": {"status_code": 103}}).encode()   # still running
            return json.dumps({"metadata": {"status_code": 200, "metadata": {"return": 0, "output": {
                "1": "/1.0/instances/m1/logs/exec-output/stdout.log"}}}}).encode()
        return mock.patch.object(incus, "OPEN", fake)

    def in_incus(self, work):
        """WORK(the centre's home, an Incus's settings) with no certificate asked for: -> (its answer, its seconds)"""
        s = {"incus_url": "https://192.0.2.9:8443", "incus_project": "", "incus_host": "h1"}
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.object(incus, "ssl_context", lambda home, settings=None: None):
            began = time.monotonic()
            got = work(home, s)
            return got, time.monotonic() - began

    def test_a_run_in_an_incus_machine_waits_no_longer_than_its_seconds(self):
        """under kit list's deadline each request of incus.run, the POST that begins the command too, waits only the
        seconds left"""
        seen = []
        with self.incus_answers(seen):
            got, took = self.in_incus(lambda home, s: incus.run_as_user(home, s, "m1", "kit list --json", 1.5,
                                                                        deadline=True))
        self.assertEqual(seen[0][0], "POST")
        self.assertTrue(all(t <= 1.5 for _, _, t in seen), seen)   # TIMEOUT (15) without the deadline
        self.assertLess(took, 1.5 + 0.1)
        self.assertFalse(got.get("done"))

    def test_the_output_of_an_incus_run_is_read_by_the_deadline_or_it_is_late(self):
        seen = []
        with self.incus_answers(seen, running=None, log=2):
            got, took = self.in_incus(lambda home, s: incus.run(home, s, "m1", "kit list --json", 1, deadline=True))
        self.assertEqual(got, {"ok": True, "done": False, "operation": self.OP, "progress": ""})
        self.assertLess(took, 1 + 0.1)
        self.assertEqual([w for _, w, _ in seen], ["exec", "operation", "log"])
        self.assertLessEqual(seen[-1][2], 1)

    def test_an_operation_with_no_deadline_waits_as_before(self):
        """the page's own reads (an operation of 10 seconds, a command of the page) keep TIMEOUT for each request"""
        seen = []
        with self.incus_answers(seen, running=None, log=0):
            got, _ = self.in_incus(lambda home, s: incus.operation(home, s, self.OP, seconds=10))
            self.assertEqual((got["done"], got["return"], got["output"]), (True, 0, "the output\n"))
            got, _ = self.in_incus(lambda home, s: incus.run(home, s, "m1", "true", 10))
            self.assertEqual(got["output"], "the output\n")
        self.assertEqual([(w, t) for _, w, t in seen],
                         [("operation", 15), ("log", 15), ("exec", 15), ("operation", 15), ("log", 15)])

    def test_the_terminal_in_an_incus_machine(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as tmp:
            s = {"incus_url": "https://192.0.2.9:8443", "incus_project": "lab", "incus_host": "h1"}
            with self.assertRaises(incus.Failed):           # no certificate yet
                incus.terminal(home, s, "m1", "kit attach ab12", os.path.join(tmp, "a"))
            d = incus.folder(home, s)
            os.makedirs(d)
            for n in (incus.CLIENT_CRT, incus.CLIENT_KEY, incus.SERVER_CRT):
                open(os.path.join(d, n), "w").close()
            conf = os.path.join(tmp, "b")
            os.mkdir(conf)
            argv = incus.terminal(home, s, "m1", ".agent-kit/bin/kit attach ab12", conf)
            self.assertEqual(argv, ["incus", "exec", "centre:m1", "-t", "--", "su", "-", "agent", "-c",
                                    ".agent-kit/bin/kit attach ab12"])
            self.assertEqual(os.readlink(os.path.join(conf, "client.key")), os.path.join(d, incus.CLIENT_KEY))
            self.assertEqual(os.readlink(os.path.join(conf, "servercerts", "centre.crt")),
                             os.path.join(d, incus.SERVER_CRT))
            with open(os.path.join(conf, "config.yml")) as f:
                text = f.read()
            self.assertIn('addr: "https://192.0.2.9:8443"', text)
            self.assertIn('project: "lab"', text)
            for bad in ("m1;x", "-m"):
                with self.assertRaises(incus.Failed):
                    incus.terminal(home, s, bad, "x", os.path.join(tmp, "c"))
            with self.assertRaises(incus.Failed):
                incus.terminal(home, s, "m1", "it's", os.path.join(tmp, "d"))
            # the address and the project are checked as call() checks them, before the client's folder is made
            for n, bad in enumerate(({"incus_url": "https://192.0.2.9:8443\n  addr: x"}, {"incus_url": "http://192.0.2.9"},
                                     {"incus_url": "https://192.0.2.9/p"}, {"incus_url": ""},
                                     {"incus_project": "lab\nx"}, {"incus_project": "a b"})):
                where = os.path.join(tmp, "bad%d" % n)
                os.mkdir(where)
                with self.assertRaises(incus.Failed, msg=bad):
                    incus.terminal(home, dict(s, **bad), "m1", "x", where)
                self.assertEqual(os.listdir(where), [], bad)


if __name__ == "__main__":
    unittest.main()
