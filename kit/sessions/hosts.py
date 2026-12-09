"""hosts.py - on the machine that is the control centre (the user's field centre, kit setup --centre), the sessions of
the centre's hosts beside this machine's, for kit list and kit start with no project (the change past-sessions,
decisions 8 to 10). Each host of the centre's store (the Hosts page) is asked at once, the centre's own way to it, for
its kit list --json (centre/agents.py sessions): a host over SSH by reach.run, with its port and its jump; each running
machine of a host's Incus by incus.run_as_user, as the user agent. A host whose access is local is this machine, here.
The hosts have WAIT seconds in all; a machine not read is one line. A running session of a host is opened by kit
attach ID there with this terminal, and an ended one is first brought back by kit restart ID there. What a host
answers is checked by the centre's code; no character that is not printable reaches the terminal."""
import contextlib, datetime, signal, threading, time

from kit import config
from kit.sessions import past

WAIT = 5        # seconds the hosts have, all at once
GRACE = 0.5     # seconds more the asks have to end by their own timeout, which kills the ssh it ran
HERE = "here"   # the machine of a row of this machine


def on(io):
    """whether this machine is the control centre: the user's field centre of the config"""
    if io.read(io.config) is None:
        return False
    try:
        kit = config.defaults()
        return config.user_fields(kit, config.read(io.config, kit)[0]).get("centre") is True
    except config.ConfigError:
        return False


def plain(text, most=200):
    """a text of another machine as it may be printed: its characters that are printable, cut"""
    return "".join(c for c in str(text) if c.isprintable())[:most]


def here(io, found, ended):
    """the rows of this machine: FOUND its running sessions (ID, project), ENDED its records (past.shown)"""
    return [{"machine": HERE, "host": None, "in": None, "id": s, "project": n, "state": "running",
             "agent": past.agent_of(past.config_of(io, s)), "ended": None, "words": ""} for s, n in found] + \
           [{"machine": HERE, "host": None, "in": None, "id": r["id"], "project": r["project"], "state": "ended",
             "agent": r["agent"], "ended": r["ended"], "words": r["words"]} for r in ended]


def gather(io, seconds=None):
    """the sessions of the centre's hosts: (rows as here() gives them, the lines "MACHINE: what happened" of each
    machine not read). The asks run in threads, all against one end SECONDS away (WAIT): each has the time left to it
    when it begins as its own timeout, and the list waits for them until GRACE after that end, so it takes SECONDS +
    GRACE at most and no ssh outlives it; one that has not answered, or whose own timeout ended it, is the line "no
    answer in SECONDS seconds". The machines of an Incus are asked after its listing, while a second is left. While
    they are asked, a signal ends them and the program (_signals_end)"""
    with _signals_end(io):
        return _gather(io, seconds)


@contextlib.contextmanager
def _signals_end(io):
    """in the main thread of kit list and kit start: SIGHUP (the terminal closed), SIGTERM (`timeout kit list`) and
    Ctrl-C end the asks' commands (reach.end_all), which in their own process groups no longer get the terminal's
    signal, and then the program, with 128 + the signal and no traceback; the handlers before are put back after.
    A second signal while they are ended is ignored: it would run end_all again inside its lock. Not in the centre's
    server, which never calls gather"""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def ending(signum):
        for s in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            signal.signal(s, signal.SIG_IGN)
        io.centre().reach.end_all()
        raise SystemExit(128 + signum)
    before = {}
    try:
        for s in (signal.SIGHUP, signal.SIGTERM):
            before[s] = signal.getsignal(s)
            signal.signal(s, lambda signum, frame: ending(signum))
        yield
    except KeyboardInterrupt:
        ending(signal.SIGINT)
    finally:
        for s, h in before.items():
            signal.signal(s, signal.SIG_DFL if h is None else h)


def _gather(io, seconds):
    seconds = WAIT if seconds is None else seconds
    try:
        hosts = io.centre_hosts()
    except (OSError, ValueError) as e:
        return [], ["the centre's hosts are not read: %s" % plain(e)]
    end = time.monotonic() + seconds
    got, lock, threads, late = {}, threading.Lock(), [], set()

    def ask(key, work):
        def run():
            try:
                answer = work()
            except Exception as e:   # the centre's code never raises; a list is no place to stop for one that did
                answer = {"ok": False, "error": "the ask stopped: %s" % type(e).__name__}
            with lock:
                got[key] = answer
        t = threading.Thread(target=run, daemon=True)
        t.start()
        threads.append(t)

    def left():
        return max(0.0, end - time.monotonic())

    def wait(threads):
        for t in threads:
            t.join(max(0.0, end + GRACE - time.monotonic()))

    def timed(key, work):
        """WORK(the seconds left); KEY marked late when the ask took all of them: its own timeout ended it"""
        given = left()
        began = time.monotonic()
        answer = work(given)
        if time.monotonic() - began >= given - 0.05:
            with lock:
                late.add(key)
        return answer

    def sessions(host, machine):
        c = io.centre()
        key = (host["name"], machine)
        return c.agents.sessions(lambda script, tail=None: timed(key, lambda s: io.on_host(
            host, machine, script, s, tail or c.agents.LIST_TAIL)))

    for h in hosts:
        if h.get("access") == "ssh":
            ask((h["name"], None), lambda h=h: sessions(h, None))
        if h.get("provider") == "incus":
            ask((h["name"], "*"), lambda h=h: timed((h["name"], "*"), lambda s: io.host_machines(h, s)))
    wait(list(threads))
    order = []   # (the machine's name, the key of its answer: of its list, or of its host's listing that failed)
    for h in hosts:
        if h.get("access") == "ssh":
            order.append((h["name"], (h["name"], None)))
        if h.get("provider") != "incus":
            continue
        with lock:
            listing = got.get((h["name"], "*"))
        if not (listing and listing.get("ok")):
            order.append((h["name"], (h["name"], "*")))
            continue
        for m in listing["machines"]:
            if left() >= 1:   # less than a second: not asked, a line as one that did not answer
                ask((h["name"], m), lambda h=h, m=m: sessions(h, m))
            order.append(("%s/%s" % (h["name"], m), (h["name"], m)))
    wait(threads)
    with lock:
        answers, ran_out = dict(got), set(late)
    rows, lines = [], []
    for name, key in order:
        a = answers.get(key)
        if a is None or not a.get("ok") and key in ran_out:
            lines.append("%s: no answer in %g seconds" % (plain(name), seconds))
        elif not a.get("ok"):
            lines.append("%s: %s" % (plain(name), plain(a.get("error") or "no answer")))
        elif not a.get("kit"):
            lines.append("%s: the kit is not on the machine" % plain(name))
        else:
            host = next(h for h in hosts if h["name"] == key[0])
            for state, part in (("running", a["sessions"]), ("ended", a.get("ended") or [])):
                rows += [{"machine": plain(name), "host": host, "in": key[1], "id": x["id"], "project": x["project"],
                          "state": state, "agent": x.get("agent"), "ended": x.get("ended"),
                          "words": plain(x.get("words") or "", past.WORDS)} for x in part]
    return rows, lines


def ordered(rows):
    """the running rows first, this machine's before the hosts'; then the ended ones, the newest first"""
    running = [r for r in rows if r["state"] == "running"]
    ended = [r for r in rows if r["state"] == "ended"]
    return sorted(running, key=lambda r: r["machine"] != HERE), \
        sorted(ended, key=lambda r: past.when(r["ended"]) or 0, reverse=True)


def shown_time(row):
    """when a row's session ended, as YYYY-MM-DD HH:MM of this machine's zone; ? when it is not a time"""
    t = past.when(row["ended"])
    return "?" if t is None else datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def open_on(io, row):
    """a running session of a host opened on this terminal: kit attach ID there, the centre's own way; its exit code"""
    rc, why = io.attach_host(row["host"], row["in"], row["id"])
    if rc is None:
        io.err.write("kit: %s on %s is not opened: %s\n" % (row["id"], row["machine"], plain(why)))
        return 1
    return rc


def back_on(io, row):
    """an ended session of a host brought back by kit restart ID there (the centre's agents.restart), then opened"""
    c = io.centre()
    io.out.write("kit restart %s on %s...\n" % (row["id"], row["machine"]))
    io.out.flush()
    got = c.agents.restart(lambda script, tail=c.incus.OUT_TAIL: io.on_host(row["host"], row["in"], script,
                                                                            c.agents.WAIT, tail), row["id"])
    if not got["ok"] or got.get("return") != 0:
        io.err.write("kit: %s on %s is not brought back: %s\n"
                     % (row["id"], row["machine"], plain(got.get("said") or got.get("error") or "no answer", 300)))
        return 1
    return open_on(io, row)
