"""tmux.py - the kit's sessions in tmux: the words that start one, and kit list, attach and kill. A session of the
kit is a tmux session named by the session's ID, with the option @agent-kit set to the project's name; any other
tmux session is not the kit's, and these commands leave it alone."""
import json, os, re, time
from kit import plan
from kit.sessions import hosts, past

MARK = "@agent-kit"
SETTLED = 120   # seconds: a younger config may be of a start still on its way to tmux, and is left
COLUMNS = 80    # a line of a list is cut there: a console wraps a longer one
PROJECT_MOST = 24   # characters of a project in an ended row, the last one … when it is longer: the first words show


def new_session(sid, name, python, main):
    """the words of one tmux call: a new session running `kit run ID`, then its mark. A lone ; is tmux's separator of
    two commands; a word that ends in ; would lose it, and none of these does (the ID and the name have no ;)"""
    return ["new-session", "-d", "-s", sid, python, "-I", main, "run", sid,
            ";", "set-option", "-t", "=%s:" % sid, MARK, name]


def respawn(pane, sid, python, main):
    """the words of one tmux call: the process of the session's pane stopped and `kit run ID` started in its place.
    The tmux session, its name, its mark and the terminals that have it open stay"""
    return ["respawn-pane", "-k", "-t", pane, python, "-I", main, "run", sid]


def pid(io, pane):
    """the process of a pane: the one `kit run ID` became (it replaces itself with the engine); None when tmux does
    not say"""
    rc, out, _ = io.tmux(["display-message", "-p", "-t", pane, "#{pane_pid}"])
    return int(out.strip()) if rc == 0 and re.fullmatch(r"[0-9]+", out.strip()) else None


def pane(io, sid):
    """the pane of the session that `kit run ID` was started in, as tmux names it (%N); None when the session has
    no such pane: a person may have closed it, and a pane he opened himself is never taken in its place"""
    rc, out, _ = io.tmux(["list-panes", "-s", "-t", "=" + sid, "-F", "#{pane_id} #{pane_start_command}"])
    for line in out.splitlines() if rc == 0 else ():
        found, _, command = line.partition(" ")
        if found.startswith("%") and command.rstrip("'\"").endswith(" run " + sid):
            return found
    return None


def _listed(io):
    """(tmux's exit code, its error output, [(ID, project)] of the kit's sessions it listed)"""
    rc, out, err = io.tmux(["list-sessions", "-F", "#{session_name} #{%s}" % MARK, "-f", "#{%s}" % MARK])
    found = []
    for line in out.splitlines() if rc == 0 else ():
        sid, _, name = line.partition(" ")
        if plan.ID.fullmatch(sid) and name:
            found.append((sid, name))
    return rc, err, found


def sessions(io):
    """[(ID, project)] of the kit's sessions; none when tmux has no server"""
    return _listed(io)[2]


def running(io):
    """[(ID, project)] of the kit's sessions, none when tmux has no server, as sessions gives them; None when tmux
    ends with another error, so that a caller can say the sessions could not be read"""
    rc, err, found = _listed(io)
    if rc != 0 and "no server running" not in err and "error connecting" not in err:
        return None
    return found


def open_session(io, sid, started=False, detached=False, word="started"):
    """the session on this terminal: tmux's switch-client inside tmux, else attach in place of the kit; with no
    terminal after a start, or detached, the command that opens it, after the word of what was done"""
    if io.environ.get("TMUX") and not detached:
        rc, _, err = io.tmux(["switch-client", "-t", "=" + sid])
        if rc != 0:
            io.err.write("kit: tmux switch-client: %s; open it: kit attach %s\n" % (err.strip(), sid))
        return 0 if rc == 0 else 1
    if detached or (started and not io.tty()):
        io.out.write("%s %s; open it: kit attach %s\n" % (word, sid, sid))
        return 0
    io.exec(["tmux", "attach-session", "-t", "=" + sid], io.environ)
    return 1


def _ours(io, cmd, args):
    """(the ID, the project) of the one argument, a session of the kit; None with the message written"""
    if len(args) != 1:
        io.err.write("kit: %s needs the ID of a session (kit list)\n" % cmd)
        return None
    name = dict(sessions(io)).get(args[0])
    if name is None:
        io.err.write("kit: no session %s of the kit (kit list)\n" % args[0])
        return None
    return args[0], name


def sweep(io):
    """the config sessions/ID.json, the MCP servers' file and the conversation's file of a session that is gone (Claude
    exited by itself, the machine restarted) removed, after the session is kept as ended (past.keep); a record whose
    conversation Claude Code removed, removed; all in the log. No session's file is removed when tmux gives no clear
    answer"""
    changes = past.prune(io)
    rc, out, err = io.tmux(["list-sessions", "-F", "#{session_name}"])
    clear = rc == 0 or "no server running" in err or "error connecting" in err
    live = {line.partition(" ")[0] for line in out.splitlines()} if rc == 0 else set()
    try:
        names = sorted(os.listdir(io.sessions)) if clear else []
    except OSError:
        names = []
    for f in names:
        sid, _, kind = f.partition(".")
        if kind not in ("json", "conversation") or not plan.ID.fullmatch(sid) or sid in live \
                or kind == "conversation" and sid + ".json" in names:
            continue
        try:
            if time.time() - os.path.getmtime(os.path.join(io.sessions, f)) < SETTLED:
                continue
        except OSError:
            continue
        if kind == "json":
            changes += past.keep(io, sid)
        for path in (io.session_file(sid), io.mcp_file(sid), io.conversation_file(sid)):
            if io.remove(path):
                changes.append({"removed": path})
    if changes:
        io.log({"command": "list", "gone": True, "changes": changes})


def table(head, rows, numbered=False):
    """the lines of a table: its columns padded to the widest, two spaces apart, the first to 5 at least (as the
    list of the running sessions); a line longer than COLUMNS loses the end of its last column (the first words) only,
    so a row keeps each word of the others (the centre takes a line of two words for a running session).
    numbered: 1, 2, ... before each row"""
    if numbered:
        head, rows = ("#",) + tuple(head), [(str(n),) + tuple(r) for n, r in enumerate(rows, 1)]
    widths = [max(len(r[i]) for r in [head] + list(rows)) for i in range(len(head) - 1)]
    widths[0 if not numbered else 1] = max(widths[0 if not numbered else 1], 5)
    lines = []
    for r in [head] + list(rows):
        fixed = "  ".join(c.ljust(w) for c, w in zip(r[:-1], widths)) + "  "
        lines.append((fixed + r[-1][:max(0, COLUMNS - len(fixed))]).rstrip())
    return lines


def short(project):
    """a project's name as an ended row shows it: PROJECT_MOST characters at most, the last one … when it is cut"""
    return project if len(project) <= PROJECT_MOST else project[:PROJECT_MOST - 1] + "…"


def ended_rows(records):
    """the rows of the ended sessions: ID, project (short), agent (- when none), when it ended, the first words"""
    return [(r["id"], short(r["project"]), r["agent"] or "-", past.shown_time(r), r["words"]) for r in records]


def list_sessions(io, args):
    """kit list: the running sessions as ID PROJECT, the lines the centre reads (control-panel, decision 14); then
    the ended ones, the newest first, each row of more than two words, and the command that brings one back.
    --json: both as one object"""
    if args not in ([], ["--json"]):
        io.err.write("kit list: takes only --json\n")
        return 2
    sweep(io)
    found = sessions(io)
    ended = past.shown(io, [s for s, _ in found])
    if args:
        io.out.write(json.dumps({"running": [{"id": s, "project": n, "agent": past.agent_of(past.config_of(io, s))}
                                             for s, n in found],
                                 "ended": [{k: r[k] for k in past.FIELDS} for r in ended]},
                                ensure_ascii=False) + "\n")
        return 0
    if hosts.on(io):
        return centre_list(io, found, ended)
    if not found:
        io.out.write("no session is running; start one: kit start PROJECT\n")
    else:
        io.out.write("%-6s %s\n" % ("ID", "PROJECT"))
        for sid, name in found:
            io.out.write("%-6s %s\n" % (sid, name))
        io.out.write("open one: kit attach ID\n")
    if ended:
        io.out.write("\nended, the newest first:\n")
        for line in table(("ID", "PROJECT", "AGENT", "ENDED", "FIRST WORDS"), ended_rows(ended)):
            io.out.write(line + "\n")
        io.out.write("bring one back with its conversation: kit restart ID\n")
    return 0


def centre_list(io, found, ended):
    """kit list on the control centre (past-sessions, decision 9): the sessions of this machine (here) and of each
    host of the centre, the column MACHINE first, in the same two parts; then a line of each machine not read"""
    far, lines = hosts.gather(io)
    running, done = hosts.ordered(hosts.here(io, found, ended) + far)
    other = "; one of another machine: kit start, then its number" if far else ""
    if not running:
        io.out.write("no session is running; start one: kit start PROJECT\n")
    else:
        for line in table(("MACHINE", "ID", "PROJECT", "AGENT"),
                          [(r["machine"], r["id"], r["project"], r["agent"] or "-") for r in running]):
            io.out.write(line + "\n")
        io.out.write("open one: kit attach ID%s\n" % other)
    if done:
        io.out.write("\nended, the newest first:\n")
        for line in table(("MACHINE", "ID", "PROJECT", "AGENT", "ENDED", "FIRST WORDS"),
                          [(r["machine"], r["id"], short(r["project"]), r["agent"] or "-", hosts.shown_time(r),
                            r["words"]) for r in done]):
            io.out.write(line + "\n")
        io.out.write("bring one back with its conversation: kit restart ID%s\n" % other)
    if lines:
        io.out.write("\nnot read:\n" + "".join(line + "\n" for line in lines))
    return 0


def attach(io, args):
    got = _ours(io, "attach", args)
    return 2 if got is None else open_session(io, got[0])


def kill(io, args):
    """the tmux session stopped, the session kept as ended (past.keep: its conversation read before the stop), and its
    config sessions/ID.json, its MCP servers' file and its conversation's file removed; all in the log"""
    got = _ours(io, "kill", args)
    if got is None:
        return 2
    sid, name = got
    at = pane(io, sid)
    cid = past.conversation(io, sid, pid(io, at) if at else None, at)
    rc, _, err = io.tmux(["kill-session", "-t", "=" + sid])
    if rc != 0:
        io.err.write("kit kill: tmux: %s\n" % err.strip())
        return 1
    changes = [{"stopped": sid}] + past.keep(io, sid, cid, io.now())
    for path in (io.session_file(sid), io.mcp_file(sid), io.conversation_file(sid)):
        if io.remove(path):
            changes.append({"removed": path})
    io.log({"command": "kill", "project": name, "id": sid, "changes": changes})
    kept = any(c.get("write") == io.past_file(sid) for c in changes)
    io.out.write("stopped %s%s\n" % (sid, "; bring it back with its conversation: kit restart %s" % sid if kept else ""))
    return 0
