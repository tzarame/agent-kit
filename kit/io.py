"""io.py - what the kit does outside the code, for the sessions and the set-up's files: the paths under
~/.config/agent-kit and of Claude Code, the plugins' folders, the processes (tmux, gh, install/gh-app.sh, claude), a
file written whole, the terminal, the clock and kit.log. A test gives a subclass with a sandbox home and fake
processes. Standard library only."""
import datetime, json, os, pwd, re, secrets, shutil, subprocess, sys, tempfile, time, types

from kit import config, files

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the kit's repository
ID_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789"
LOG_MAX = 1 << 20                                   # above 1 MiB, kit.log is moved to kit.log.1
TMUX_INPUT_WAIT = 10                                # seconds tmux has to take a text from its input
# what install/gh-app.sh env sets; an inherited one would make it print nothing, or count from it
MACHINE_VARS = ("AGENT_KIT_MACHINE", "GIT_CONFIG_COUNT")
GIT_PAIR = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
CONVERSATION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")   # an ID of Claude Code's


def why(e):
    """the message of an error: of an OSError, the file and the system's words"""
    if isinstance(e, OSError) and e.strerror:
        return "%s: %s" % (e.filename, e.strerror) if e.filename else e.strerror
    return str(e)


class Io:
    def __init__(self, environ=None, home=None):
        self.environ = dict(os.environ if environ is None else environ)
        self.home = home or self.environ.get("HOME") or os.path.expanduser("~")
        self.kit = ROOT
        self.main = os.path.join(ROOT, "kit", "__main__.py")
        self.entry = os.path.join(ROOT, "bin", "kit")   # the one entry of both modes; ~/.local/bin/kit links to it
        self.python = sys.executable or "python3"
        self.conf = os.path.join(self.home, ".config", "agent-kit")
        self.config = os.path.join(self.conf, "config.json")
        self.sessions = os.path.join(self.conf, "sessions")
        self.past = os.path.join(self.conf, "past")         # the sessions that ended, to bring one back
        self.engines = os.path.join(self.conf, "engines")   # the engines' own files, ENGINE/ID each session
        self.log_path = os.path.join(self.conf, "kit.log")
        # the root folder of the projects: AGENT_KIT_ROOT, else the home folder
        self.root = os.path.abspath(self.expand(self.environ.get("AGENT_KIT_ROOT") or self.home))
        self.shared = os.path.join(self.home, ".local", "share", "agent-kit", "plugins")
        self.tasks = os.path.join(self.home, ".local", "share", "agent-kit", "tasks")   # PROJECT/ID.md each task
        # the machine's own agents and plugins: no update reads or writes them
        self.own = self.conf
        self.command = os.path.join(self.home, ".local", "bin", "kit")
        self.bashrc = os.path.join(self.home, ".bashrc")
        # the user's unit of the autostart, in the user's own folder of units, and the link that enables it
        units = os.path.join(self.home, ".local", "share", "systemd", "user")
        self.unit = os.path.join(units, "kit-autostart.service")
        self.unit_link = os.path.join(units, "default.target.wants", "kit-autostart.service")
        # the user's unit that keeps the control centre up (the change centre-run), and its link
        self.centre_unit = os.path.join(units, "kit-centre.service")
        self.centre_unit_link = os.path.join(units, "default.target.wants", "kit-centre.service")
        # Claude Code's own files that the set-up writes a few keys of
        self.claude_state = os.path.join(self.home, ".claude.json")
        self.claude_settings = os.path.join(self.home, ".claude", "settings.json")
        self.out, self.err, self.inp = sys.stdout, sys.stderr, sys.stdin

    def expand(self, path):
        """the path with a leading ~ as the home folder"""
        if path == "~" or path.startswith("~/"):
            return self.home + path[1:]
        return path

    def session_file(self, sid):
        return os.path.join(self.sessions, sid + ".json")

    def mcp_file(self, sid):
        """the MCP servers of the session, given by --mcp-config"""
        return os.path.join(self.sessions, sid + ".mcp.json")

    def conversation_file(self, sid):
        """the conversation the running session is in, as the hook of agent-kit last wrote it
        (scripts/session-conversation.sh)"""
        return os.path.join(self.sessions, sid + ".conversation")

    def past_file(self, sid):
        """the record of a session that ended (kit/sessions/past.py)"""
        return os.path.join(self.past, sid + ".json")

    def content(self):
        """the folder the config names to be read over the kit's content/ (content.dir), or None. A config that
        cannot be read gives None: the start reads it again and names the fault"""
        try:
            named = (config.read_json(self.config).get("content") or {}).get("dir")
        except (OSError, config.ConfigError, AttributeError):
            named = None
        return self.expand(named) if isinstance(named, str) and named.startswith(("/", "~/")) else None

    def sources(self):
        """the folders that may hold plugins/ and agents/, a later one over an earlier: the old place of the machine's
        own, the kit's content/, the folder the config names, the machine's own"""
        return [s for s in (os.path.dirname(self.shared), os.path.join(self.kit, "content"), self.content(), self.own)
                if s]

    def plugins(self):
        """{name: folder} of the plugins of the sources; a folder is a plugin when it has .claude-plugin/plugin.json"""
        found = {}
        for top in (os.path.join(s, "plugins") for s in self.sources()):
            for n in sorted(os.listdir(top)) if os.path.isdir(top) else ():
                p = os.path.join(top, n)
                if os.path.isfile(os.path.join(p, ".claude-plugin", "plugin.json")):
                    found[n] = p
        return found

    def claude_dir(self):
        """Claude Code's own folder of the user's"""
        return self.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(self.home, ".claude")

    def process(self, pid):
        """Claude Code's file of its running process PID, sessions/PID.json, as an object; None when there is none
        of that process. The file is Claude Code's own and its fields are not documented: read on 2026-12-06
        (2.1.337), it is there while the process runs, with pid, sessionId (the conversation; /clear changes it to
        the new one's) and status (idle, busy, waiting, shell)"""
        try:
            with open(os.path.join(self.claude_dir(), "sessions", "%d.json" % pid), encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            return None
        return doc if isinstance(doc, dict) and doc.get("pid") == pid else None

    def conversation(self, pid, folder, pane):
        """the conversation the running process PID of Claude Code is in, when the process is the session's: its
        file says it runs in the folder (cwd) and, when it names a tmux pane (tmux: "SESSION:@W.%P", 2.1.337), in
        the pane; and its sessionId is a conversation of the folder kept on the machine, which --resume finds from
        the folder. None otherwise: a file left by a process that ended, whose PID came again, is not taken"""
        doc = self.process(pid) or {}
        cid, cwd, where = doc.get("sessionId"), doc.get("cwd"), doc.get("tmux")
        if not isinstance(cid, str) or not CONVERSATION.fullmatch(cid) or not isinstance(cwd, str) \
                or os.path.realpath(cwd) != os.path.realpath(folder) \
                or where is not None and not (isinstance(where, str) and where.endswith("." + pane)):
            return None
        return cid if os.path.isfile(os.path.join(self.chats(folder), cid + ".jsonl")) else None

    def chats(self, folder):
        """Claude Code's folder of the conversations of a folder: projects/NAME, where NAME is the folder's path
        with - for each character that is not a letter or a digit"""
        return os.path.join(self.claude_dir(), "projects", re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(folder)))

    def talked(self, folder):
        """whether Claude Code has a conversation of the folder: a .jsonl file in its folder of conversations"""
        try:
            names = os.listdir(self.chats(folder))
        except OSError:
            return False
        return any(n.endswith(".jsonl") for n in names)

    def chats_by_age(self, folder):
        """the IDs of the folder's conversations Claude Code keeps, the one written last first"""
        base, found = self.chats(folder), []
        try:
            names = os.listdir(base)
        except OSError:
            return []
        for n in names:
            if n.endswith(".jsonl") and re.fullmatch(r"[A-Za-z0-9-]{1,64}", n[:-len(".jsonl")]):
                try:
                    found.append((os.path.getmtime(os.path.join(base, n)), n[:-len(".jsonl")]))
                except OSError:
                    pass
        return [cid for _, cid in sorted(found, reverse=True)]

    def kept(self, folder, cid):
        """whether Claude Code has the conversation of this ID in the folder, to go on with it by --resume"""
        return bool(re.fullmatch(r"[A-Za-z0-9-]{1,64}", cid or "")) \
            and os.path.isfile(os.path.join(self.chats(folder), cid + ".jsonl"))

    def spawn(self, args):
        """the kit run again with these words, apart from this process: it outlives it, and nothing waits for it"""
        subprocess.Popen([self.python, "-I", self.main] + list(args), env=self.environ, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def agent_files(self):
        """{name: its file} of the agents of the sources: agents/NAME.json of each"""
        found = {}
        for top in self.sources():
            folder = os.path.join(top, "agents")
            for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
                if n.endswith(".json") and config.NAME.fullmatch(n[:-5]):
                    found[n[:-5]] = os.path.join(folder, n)
        return found

    def agent(self, name):
        """the description of a source's agent, checked, or None when no source has it. A file's field that is not
        a path from / or ~/ is a path from the folder agents/, and may not leave the source. ConfigError names the
        file and the field"""
        path = self.agent_files().get(name)
        if path is None:
            return None
        # the machine's own agents lie beside its keys: their files stay in agents/ itself
        own = os.path.realpath(os.path.dirname(path)) == os.path.realpath(os.path.join(self.own, "agents"))
        return config.description(path, own)

    @staticmethod
    def _text(path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def machine_text(self):
        """what `install/gh-app.sh env` prints: lines of export for GitHub as the App, none when the machine has no
        App's key. The inherited variables it sets are left out of its run. OSError when it fails"""
        env = {k: v for k, v in self.environ.items() if k not in MACHINE_VARS and not k.startswith(GIT_PAIR)}
        try:
            r = subprocess.run(["bash", os.path.join(self.kit, "install", "gh-app.sh"), "env"], env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise OSError("install/gh-app.sh env: no answer in 30 seconds")
        if r.returncode != 0:
            raise OSError("install/gh-app.sh env: %s" % (r.stderr.strip() or "exit code %d" % r.returncode))
        return r.stdout

    def claude_version(self):
        """the version Claude Code says, its first word; None when it is not installed or does not answer"""
        try:
            r = subprocess.run(["claude", "--version"], env=self.environ, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        words = r.stdout.split()
        return words[0] if r.returncode == 0 and words else None

    def git_dirs(self, folder):
        """(the git folder, the common folder, the top of the working tree) of the git repository the folder is in,
        absolute (git rev-parse --git-dir --git-common-dir --show-toplevel; a linked worktree's git folder is not
        the common one); None when it is in none, in a bare one, or git cannot say"""
        try:
            r = subprocess.run(["git", "-C", folder, "rev-parse", "--path-format=absolute", "--git-dir",
                                "--git-common-dir", "--show-toplevel"],
                               env=self.environ, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        lines = r.stdout.split("\n")
        if r.returncode or len(lines) != 4 or lines[3] or not all(x.startswith("/") for x in lines[:3]):
            return None
        return tuple(lines[:3])

    def claude(self, args, cwd):
        """claude with these words in the folder cwd: (its exit code, its output, its errors)"""
        try:
            r = subprocess.run(["claude"] + list(args), cwd=cwd, env=self.environ, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=120)
        except FileNotFoundError:
            return 127, "", "claude is not installed\n"
        except subprocess.TimeoutExpired:
            return 1, "", "claude: no answer in 120 seconds\n"
        return r.returncode, r.stdout, r.stderr

    def read(self, path):
        """the file's text; None when there is no file"""
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def read_as_is(self, path):
        """the file's text with its line ends as they are; None when it cannot be read as text: not there, a folder,
        not UTF-8, not allowed"""
        try:
            with open(path, encoding="utf-8", newline="") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return None

    def put(self, path, text, mode=None):
        """the file at path with this text, written whole: a new file in its folder, moved into place; a link's
        target is written, so the link stays. Its mode is mode, else that of the file there, else 600"""
        path = os.path.realpath(path)
        if mode is None:
            try:
                mode = os.stat(path).st_mode & 0o7777
            except FileNotFoundError:
                mode = 0o600
        files.put(path, text.encode("utf-8"), mode)

    def exists(self, path):
        """whether there is a file, a folder or a link at path, also a link to nothing"""
        return os.path.lexists(path)

    def link(self, path, target):
        """a link at path to target, its folder made"""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(target, path)

    def linger(self):
        """(the user's name, whether the user's units run from the machine's start with no login: the mark that
        loginctl enable-linger leaves)"""
        name = pwd.getpwuid(os.getuid()).pw_name
        return name, os.path.exists(os.path.join("/var/lib/systemd/linger", name))

    def enable_linger(self):
        """loginctl enable-linger as the user, no sudo and no question (polkit may allow it); its exit code"""
        try:
            return subprocess.run(["loginctl", "enable-linger"], stdin=subprocess.DEVNULL, capture_output=True,
                                  env=self.environ).returncode
        except FileNotFoundError:
            return 127

    def append(self, path, text):
        """the text added at the end of the file at path (a link's target), which is made with mode 644 (less the
        umask) when there is none"""
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(text)

    PROGRAMS = ("git", "tmux", "curl", "python3", "claude")   # what install/setup.sh --prepare gets

    def unready(self):
        """what a session needs and the machine lacks: the programs not on the PATH with ~/.local/bin, and
        "first-run" while ~/.claude.json has not the mark of Claude Code's first run; [] when ready"""
        path = os.path.join(self.home, ".local", "bin") + ":" + self.environ.get("PATH", "/usr/bin:/bin")
        lack = [p for p in self.PROGRAMS if shutil.which(p, path=path) is None]
        try:
            with open(self.claude_state, encoding="utf-8") as f:
                done = json.load(f).get("hasCompletedOnboarding") is True
        except (OSError, ValueError, AttributeError):
            done = False
        return lack + ([] if done else ["first-run"])

    def prepare(self):
        """install/setup.sh --prepare on this terminal: its exit code"""
        return subprocess.run(["bash", os.path.join(self.kit, "install", "setup.sh"), "--prepare"],
                              env=self.environ).returncode

    def github(self, env):
        """whether gh is signed in to GitHub with these variables (the App's token among them, or its own login)"""
        try:
            return subprocess.run(["gh", "auth", "status"], env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True).returncode == 0
        except FileNotFoundError:
            return False

    def github_login(self, env):
        """gh auth login in the browser, on the terminal; its exit code"""
        try:
            return subprocess.run(["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https",
                                   "--web"], env=env).returncode
        except FileNotFoundError:
            return 127

    def _gh(self, words, env):
        """gh with these words, nothing on its input: (the exit code, its output, its words of error)"""
        try:
            r = subprocess.run(["gh"] + words, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=60)
        except FileNotFoundError:
            return 127, "", "gh is not on the machine"
        except subprocess.TimeoutExpired:
            return 124, "", "no answer in 60 seconds"
        return r.returncode, r.stdout, r.stderr.strip()

    def issues(self, repo, env, most, label=""):
        """the open issues of a repository on GitHub, as gh lists them (the newest first), most of them at most, of
        the label when one is named: (the exit code, gh's output: a JSON list of {"number", "title", "labels"}, its
        words of error)"""
        return self._gh(["issue", "list", "--repo", repo, "--state", "open", "--limit", str(most),
                         "--json", "number,title,labels"] + (["--label=" + label] if label else []), env)

    def visibility(self, repo, env):
        """who sees a repository on GitHub, as gh says it: (the exit code, gh's output: {"visibility": "PUBLIC",
        "PRIVATE" or "INTERNAL"}, its words of error)"""
        return self._gh(["repo", "view", repo, "--json", "visibility"], env)

    def clone(self, repo, folder, env):
        """gh repo clone REPO FOLDER on the terminal; its exit code"""
        return subprocess.run(["gh", "repo", "clone", repo, folder], env=env).returncode

    def tmux(self, args, cwd=None):
        """tmux with these words: (its exit code, its output, its errors)"""
        try:
            r = subprocess.run(["tmux"] + list(args), cwd=cwd, env=self.environ, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True)
        except FileNotFoundError:
            return 127, "", "tmux is not installed"
        return r.returncode, r.stdout, r.stderr

    def tmux_input(self, args, text):
        """tmux with these words and the text on its input, for load-buffer -: (its exit code, its output, its
        errors). The text is never a word of tmux's command line, which tmux reads for its separator ;"""
        try:
            r = subprocess.run(["tmux"] + list(args), env=self.environ, input=text, capture_output=True, text=True,
                               timeout=TMUX_INPUT_WAIT)
        except FileNotFoundError:
            return 127, "", "tmux is not installed"
        except subprocess.TimeoutExpired:
            return 124, "", "tmux did not end in %d seconds" % TMUX_INPUT_WAIT
        return r.returncode, r.stdout, r.stderr

    def has_session(self, sid):
        return self.tmux(["has-session", "-t", "=" + sid])[0] == 0

    # the control centre's hosts (past-sessions, decisions 9 and 10): only on the machine that is the centre
    def centre(self):
        """the control centre's own modules (centre/: agents, incus, reach, ssh_add, store), its folder first on the
        path, as the centre itself reads them; read only when this machine is the centre"""
        folder = os.path.join(self.kit, "centre")
        if folder not in sys.path:
            sys.path.insert(0, folder)
        import agents, incus, reach, ssh_add, store   # noqa: E402 - the centre's modules are names of its folder
        return types.SimpleNamespace(agents=agents, incus=incus, reach=reach, ssh_add=ssh_add, store=store)

    def centre_hosts(self):
        """the hosts of the centre's store (~/.config/agent-kit/centre/hosts.json, the Hosts page); [] when none.
        Raises OSError and ValueError of a file that is not read"""
        c = self.centre()
        return [h for h in c.store.Store(os.path.join(self.conf, "centre")).hosts()
                if isinstance(h, dict) and isinstance(h.get("name"), str)]

    def on_host(self, host, machine, script, seconds, tail):
        """a script of the centre run on a host over SSH (machine None: reach.run, its port and its jump), or in a
        machine of its Incus as the user agent (incus.run_as_user): the answer of either"""
        c = self.centre()
        if machine is None:
            return c.reach.run(self.home, host, script, seconds, tail)
        return c.incus.run_as_user(self.home, c.incus.host_settings(host), machine, script, seconds, tail,
                                   deadline=True)   # the list's own end: no request runs past it

    def host_machines(self, host, seconds):
        """the running machines of a host's Incus: {"ok": true, "machines": [names]}, or the answer that failed"""
        c = self.centre()
        got = c.incus.call(self.home, c.incus.host_settings(host), "GET", "/1.0/instances?recursion=1",
                           timeout=seconds)
        if not got["ok"]:
            return got
        return {"ok": True, "machines": sorted(i["name"] for i in c.incus.listed(got["data"])
                                               if isinstance(i, dict) and i.get("status") == "Running"
                                               and isinstance(i.get("name"), str))}

    def attach_host(self, host, machine, sid):
        """kit attach ID run on a host with this terminal, the centre's own way to it: ssh -t (its port, its jump), or
        incus exec -t in a machine of its Incus as the user agent, by the Incus client with a folder of the moment,
        removed after. -> (the attach's exit code, None), or (None, why it was not run)"""
        c = self.centre()
        remote = ".agent-kit/bin/kit attach " + sid   # plain words: the login shell there runs them in the home
        if machine is None:
            try:
                argv = c.reach.terminal(self.home, host, remote)
            except (c.store.Invalid, c.ssh_add.Failed) as e:
                return None, str(e)
            return subprocess.call(argv), None
        if shutil.which("incus", path=self.environ.get("PATH")) is None:
            return None, "the Incus client (incus) is not on this machine; inside the machine: kit attach %s" % sid
        with tempfile.TemporaryDirectory(prefix="kit-incus-") as conf:
            try:
                argv = c.incus.terminal(self.home, c.incus.host_settings(host), machine, remote, conf)
            except c.incus.Failed as e:
                return None, str(e)
            return subprocess.call(argv, env=dict(self.environ, INCUS_CONF=conf)), None

    def new_id(self):
        return "".join(secrets.choice(ID_CHARS) for _ in range(4))

    def now(self):
        return datetime.datetime.now().astimezone().isoformat(timespec="seconds")

    def tty(self):
        return self.inp.isatty() and self.out.isatty()

    def wait(self):
        self.inp.readline()

    def pause(self, seconds):
        time.sleep(seconds)

    def remove(self, path):
        """the file removed; False when it was not there"""
        try:
            os.unlink(path)
        except FileNotFoundError:
            return False
        return True

    def chdir(self, folder):
        os.chdir(folder)

    def exec(self, argv, env):
        """the process replaced by argv, found on env's PATH; returns only by an OSError, which names argv[0]"""
        try:
            os.execvpe(argv[0], argv, env)
        except OSError as e:
            raise OSError(e.errno, e.strerror, argv[0]) from None

    def log(self, record):
        """the record as one line of JSON, the time first, added to kit.log (mode 600); kit.log is moved to kit.log.1
        when it is above 1 MiB"""
        line = json.dumps(dict({"time": self.now()}, **record), ensure_ascii=False, separators=(",", ":")) + "\n"
        os.makedirs(self.conf, mode=0o700, exist_ok=True)
        try:
            if os.path.getsize(self.log_path) > LOG_MAX:
                os.replace(self.log_path, self.log_path + ".1")
        except FileNotFoundError:
            pass
        fd = os.open(self.log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line)
