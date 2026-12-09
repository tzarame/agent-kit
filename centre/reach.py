"""reach.py - a host the centre reaches itself, with no hypervisor between: this machine ("local") or a machine over
SSH ("ssh"). The two things the centre does there are the two it does in a machine of Incus (incus.put_file, incus.run):
a file put, a command run; the kit's install (install_kit) and the host's state (state) are made of them, and the
answers have the same shape: {"ok": true, "done": true, "return": the exit code, "output": the end of what it wrote},
or {"ok": false, "error": "short text"}; an input refused before anything ran also has "invalid": true. Never raises.

Over SSH the centre signs in with its own key (ssh_add.ensure_key: made once, the private key never leaves its
folder), which the owner puts in the user's authorized_keys himself (enroll() gives the line). The machine's host key
is taken at the first contact and pinned from then on, in the centre's own known_hosts file, not the user's. A host
may have its own port and a jump host (USER@HOST[:PORT]) gone through: the centre signs in there with the same key,
and that machine's host key is pinned the same way. The
command is a script given to `sh` on the machine through SSH's input, so the login shell there (bash, fish, zsh) never
reads it; the user's own ssh config is not read. On this machine the script runs as the centre's own user, in its
home, with none of the centre's own variables.

The kit comes as a git bundle of the centre's own copy, put in the user's home (not /tmp: a name there can be taken by
another user of the machine); no secret goes with it. The machine needs git, python3, tmux and curl: unlike a machine
made by Incus, nothing installs them here, and the install says which is missing."""
import atexit, os, re, shlex, signal, subprocess, threading, time
import incus, ssh_add, store

ACCESS = ("local", "ssh")
BUNDLE = ".agent-kit-centre.bundle"   # in the user's home on the host
SHORT, LONG = 30, 900                 # seconds: the state (two hops to connect, 10 each, and the sign-ins, 5), the install
PATH_RE = re.compile(r"[A-Za-z0-9._-]{1,100}")   # a file put: a plain name in the user's home
END_WAIT = 0.5   # seconds a command's process group has after SIGTERM before SIGKILL
# the sign-ins are asked of the programs themselves, by their exit codes only: nothing of an account is read or sent
STATE = """exec 2>&1
cd || exit 2
PATH="$HOME/.local/bin:$PATH"
echo reached
test -x .agent-kit/bin/kit && echo kit
# gh asks GitHub: a host with no way out must not look unreached. Each program has 5 seconds, the two at once, and
# is then killed by the shell itself: not every machine has `timeout`, and a program may not end when asked to
ask() {
  "$1" auth status >/dev/null 2>&1 </dev/null & a=$!
  (sleep 5; kill -9 "$a") >/dev/null 2>&1 </dev/null & k=$!
  { wait "$a"; } 2>/dev/null; r=$?   # what the shell says of a program it killed is not the answer of the machine
  kill "$k" 2>/dev/null
  case $r in 0) echo "$1=in" ;; 137|265) echo "$1=late" ;; *) echo "$1=out" ;; esac   # killed by 9: 128+9, in ksh 256+9
}
for p in claude gh; do command -v "$p" >/dev/null && ask "$p" & done
wait
echo commit=$(git -C .agent-kit rev-parse --short HEAD 2>/dev/null)
exit 0
"""
KIT_INSTALL = """exec 2>&1
cd || exit 2
trap 'rm -f %(b)s' EXIT
for p in git python3 tmux curl; do
  command -v "$p" >/dev/null || { echo "$p is needed on the machine: install it first"; exit 3; }
done
test -d .agent-kit || git -c init.defaultBranch=main -c advice.detachedHead=false clone -q %(b)s .agent-kit || exit 4
.agent-kit/bin/kit setup --no-update --no-start </dev/null
""" % {"b": BUNDLE}


def refused(text):
    return {"ok": False, "invalid": True, "error": text}


def known_hosts(home):
    return os.path.join(ssh_add.key_paths(home)[0], "known_hosts")


def enroll(home, host):
    """what the owner needs to let the centre in on a host over SSH: {"ok": true, "public": the centre's public key,
    "authorize": where it goes}. A local host needs nothing: {"ok": true}."""
    if host.get("access") != "ssh":
        return {"ok": True}
    try:
        pub = ssh_add.ensure_key(home)
    except ssh_add.Failed as e:
        return {"ok": False, "error": incus.short(str(e))}
    also = (" and on the jump host, as the user %s" % host["jump"].split("@")[0]) if host.get("jump") else ""
    return {"ok": True, "public": pub,
            "authorize": "on the machine, as the user %s%s: add the line to ~/.ssh/authorized_keys" % (host.get("user", ""), also)}


def _argv(home, host, remote):
    """the command that runs `remote` (plain words) on the host; -> (argv, env, cwd). Raises store.Invalid."""
    if host.get("access") == "local":
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "USER", "LOGNAME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
        return remote.split(" "), dict(env, HOME=home), home   # the centre's own variables stay with the centre
    if host.get("access") != "ssh":
        raise store.Invalid("the centre does not reach this host itself: it has no access set")
    address, user = store.check_host_address(host.get("address")), store.check_ssh_user(host.get("user"))
    if not address or not user:
        raise store.Invalid("a host over SSH has an address and a user")
    key = ssh_add.key_paths(home)[1]
    if not os.path.isfile(key):
        ssh_add.ensure_key(home)
    port, jump = store.check_ssh_port(host.get("port")), store.check_ssh_jump(host.get("jump") or "")
    base = [ssh_add.ssh_program(), "-F", "/dev/null", "-o", "ForwardAgent=no", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "UserKnownHostsFile=" + known_hosts(home), "-o", "ConnectTimeout=10", "-o", "IdentitiesOnly=yes", "-i", key]
    via = []
    if jump:   # not -J: the ssh it starts gets neither the key nor the known_hosts file, and reads the user's config
        to, _, jport = jump.partition(":")
        via = ["-o", "ProxyCommand=" + " ".join(shlex.quote(w) for w in base + (["-p", jport] if jport else []) + ["-W", "[%h]:%p", to])]
    return base + via + (["-p", str(port)] if port else []) + [user + "@" + address, "--", remote], None, None


def terminal(home, host, remote):
    """the command that runs `remote` (plain words) on a host over SSH with this terminal (-t), as kit attach ID that
    a person then works in: the same sign-in, host key, port and jump as run(); -> argv. Raises store.Invalid and
    ssh_add.Failed"""
    if host.get("access") != "ssh":
        raise store.Invalid("the centre does not reach this host over SSH")
    argv = _argv(home, host, remote)[0]
    return argv[:1] + ["-t"] + argv[1:]


_running, _lock = set(), threading.Lock()   # the commands of _do not ended yet: their process groups
_closed = []   # not empty once end_all() has run: the program ends, and _do starts nothing more


def _gone(p):
    """whether P has ended, without reaping it: until it is reaped its number is still its process group's"""
    try:
        return os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:   # reaped already (its own thread's wait): the group is no longer known to be its own
        return None


def _end(p):
    """the process group of P ended: SIGTERM, then SIGKILL once P has ended or after END_WAIT seconds; then P reaped.
    The ssh that a jump's ProxyCommand started is in it, and would otherwise live on until its ConnectTimeout. A P
    reaped already is left: its group's number may be another's by now"""
    if p.returncode is not None:
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:   # the group is gone
        pass
    until = time.monotonic() + END_WAIT
    gone = _gone(p)
    while gone is False and time.monotonic() < until:
        time.sleep(0.01)
        gone = _gone(p)
    if gone is not None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    p.wait()


@atexit.register
def end_all():
    """the commands still running ended, and no other started: at the program's end (kit list left by Ctrl-C while
    its asks run in their threads), and by kit list's own SIGHUP and SIGTERM (hosts.gather), as in their own process
    groups the terminal's signal no longer reaches them"""
    with _lock:
        _closed.append(True)
        left = [p for p in _running if p.returncode is None]
    for p in left:
        _end(p)


def _do(home, host, remote, data, timeout, tail=incus.OUT_TAIL):
    """REMOTE run on the host with DATA as its input, in a process group of its own: at the timeout the whole group is
    ended (_end), so no ssh of it outlives the answer"""
    try:
        argv, env, cwd = _argv(home, host, remote)
    except store.Invalid as e:
        return refused(incus.short(str(e)))
    except ssh_add.Failed as e:
        return {"ok": False, "error": incus.short(str(e))}
    try:
        with _lock:   # begun and known as one step: end_all() sees each command, or none begins after it
            if _closed:
                return {"ok": False, "error": "the program ends"}
            p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                 cwd=cwd, start_new_session=True)
            _running.add(p)
    except OSError:
        return {"ok": False, "error": "the command could not run on the centre's machine"}
    with p:
        try:
            stdout, stderr = p.communicate(data, timeout=timeout)
        except subprocess.TimeoutExpired:
            _end(p)
            return {"ok": False, "error": "no end after %d seconds" % timeout}
        except BaseException:
            _end(p)
            raise
        finally:
            with _lock:
                _running.discard(p)
    out = stdout.decode("utf-8", "replace")
    if host.get("access") == "ssh" and p.returncode == 255:   # ssh's own failure: no sign-in, no answer, a changed host key
        err = [x.strip() for x in stderr.decode("utf-8", "replace").splitlines() if x.strip()]
        if host.get("jump") and err and "UNKNOWN port" in err[-1]:   # the way through the jump failed: ssh's last line names no machine
            hop = host["jump"].split(":")[0].split("@")[1]
            # the jump host as a whole word: 192.0.2.1 is not named by a line about 192.0.2.15
            named = re.compile(r"(?<![A-Za-z0-9.-])%s(?![A-Za-z0-9-]|\.[A-Za-z0-9])" % re.escape(hop), re.I)
            said = next((x for x in reversed(err[:-1]) if named.search(x)), "")
            return {"ok": False, "error": "the jump host: " + ssh_add.short(said) if said
                    else "no way through the jump host (ssh does not say whether it or the host behind it refused): "
                    + ssh_add.short(err[-2] if len(err) > 1 else err[-1])}
        return {"ok": False, "error": ssh_add.short("\n".join(err))}
    return {"ok": True, "done": True, "return": p.returncode, "output": out[-tail:]}


def run(home, host, script, timeout=LONG, tail=incus.OUT_TAIL):
    """a shell script run on the host as its user, in the home folder; tail: the characters kept of its output"""
    return _do(home, host, "sh", script.encode("utf-8"), timeout, tail)


def put_file(home, host, name, data):
    """a file written in the user's home on the host; name: a plain file name"""
    if not isinstance(name, str) or not PATH_RE.fullmatch(name) or name.startswith("-"):
        return refused("the file: a plain name of letters, digits, dot, dash and underscore")
    got = _do(home, host, "dd of=" + name, data, LONG)
    if got["ok"] and got["return"] != 0:
        return {"ok": False, "error": "the machine took no file"}
    return {"ok": True} if got["ok"] else got


def state(home, host):
    """{"ok": true, "reached": true, "kit": whether the kit is there, "commit": its short commit or "", "claude" and
    "github": "in" or "out" for the sign-in of Claude Code and of gh as the host's user, "" when the program is not
    there, "late" when it gave no answer in 5 seconds and was killed}"""
    got = run(home, host, STATE, SHORT)
    if not got["ok"]:
        return got
    lines = got["output"].split()
    if got["return"] != 0 or lines[:1] != ["reached"]:
        return {"ok": False, "error": "the machine gave no answer the centre can read"}
    said = dict(l.split("=", 1) for l in lines if "=" in l)
    kit = "kit" in lines
    commit = said.get("commit", "") if kit and re.fullmatch(r"[0-9a-f]{7,40}", said.get("commit", "")) else ""
    sign = lambda p: said.get(p) if said.get(p) in ("in", "out", "late") else ""
    return {"ok": True, "reached": True, "kit": kit, "commit": commit, "claude": sign("claude"), "github": sign("gh")}


def install_kit(home, host, kit):
    """the kit put on the host and set up there as its user: the answer of run(); the set-up's exit code is "return"
    (1 also when only a sign-in is left, 3 when a program is missing). A kit already there is kept. Safe to run again."""
    try:
        data = incus.kit_bundle(kit)
    except incus.Failed as e:
        return {"ok": False, "error": incus.short(str(e))}
    put = put_file(home, host, BUNDLE, data)
    return run(home, host, KIT_INSTALL) if put["ok"] else put
