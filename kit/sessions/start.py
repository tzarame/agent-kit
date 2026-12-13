"""start.py - kit start PROJECT [KEYS]: first each check (the keys, the config, the project and its folder, the
plugins, the plan), then each write (the first config or the migration of the user's copy, the clone, the project's
entry, sessions/ID.json), one tmux
session of the kit that runs `kit run ID`, and the attach. Each change goes to kit.log whole, a secret only as its
fingerprint. A dry run prints the session's config and what the start would do, and changes nothing."""
import json, os, re

from kit import config, engines, files, old, plan, quoted
from kit.engines import claude
from kit.io import why
from kit.sessions import hosts, mcpfiles, past, run, tmux

IDS_TRIED = 100                                     # random IDs tried before the start gives up
WATCH_TRIES, WATCH_PAUSE = 5, 1.0                   # a session not opened is looked at this often, seconds apart
# what Claude Code shows when it waits on a question (2.1.x); the prompt line when it does not
WAITS = (("trust", ("trust this folder", "Do you trust the files")),
         ("first-run", ("Choose the text style", "Select login method", "Let's get started")))
# a choice Claude Code asks of its own, under the line that opens it, as a notice of a new default at the start
# ("Enter to confirm · Esc to close", 2.1.337), or a tool's question
CHOICE = ("Enter to confirm", "Esc to close", "Esc to cancel")
# work going on in the background, said under the prompt's box: "1 shell · ↓ to manage" (2.1.337, on the staging);
# a restart would end it
BACKGROUND = re.compile(r"to manage|\b\d+ (?:shells?|agents?|tasks?)\b")
ASKED = {"trust": "Claude Code's trust question", "first-run": "Claude Code's first-run question",
         "choice": "a choice in Claude Code"}
PROMPT = "\u276f"
RULE = "\u2500"                                       # the line that opens the box of Claude Code's prompt
BUSY = "esc to interrupt"                            # Claude Code's line under its prompt while it works (2.1.337)
IDLE_PAUSE = 1.0                                     # seconds between the two reads of a pane that tell it idle
KNOWN = "--known"                                   # kit start: a project of the config only
NOT_IDLE = 75                                        # restart's own code: the pane was not idle at the respawn
ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
SGR = re.compile(r"\x1b\[([0-9;:]*)m")
ALL_ROUNDS, ALL_PAUSE = 40, 15.0                     # kit restart --all waits so for a busy session: 10 minutes
NO_GITHUB = ("GitHub is not signed in, and %s must be cloned into %s: sign in with gh auth login, or install the kit "
             "with kit setup --app-client-id ID for the App; then start again")


def _user(io):
    """(the user's config brought to the kit's version, the kit's defaults, whether the defaults are to be copied, the
    migration the file needs); with no file yet the defaults are the user's config"""
    kit = config.defaults()
    if not io.exists(io.config):
        return kit, kit, True, []
    return config.read(io.config, kit)[0], kit, False, config.migrate(config.read_json(io.config), kit)[1]


def github_env(io):
    """the environment gh runs in on this machine: as the App when the machine has its key, else the user's login"""
    return run.child_env(io.environ, {"env": _machine(io)})


def repository(io, name):
    """the repository on GitHub the machine's config names for the project (owner/name), or None"""
    return (config.project(_user(io)[0], name) or {}).get("repo") or None


def _project(io, user, name, repo, known=False):
    """(the project's entry, whether it is new, the repository to clone or None, the folder made absolute). An entry
    of the config is used as it is, its folder ROOT/NAME when it names none; with no entry, the folder ROOT/NAME and
    its old file, read once. known (--known): a name with no entry is refused first, before anything else"""
    entry, new = config.project(user, name), False
    if known and entry is None:
        raise plan.PlanError("kit start: no project %s in the config, and %s takes none other: no folder is taken "
                             "as a new project and no repository is cloned" % (name, KNOWN))
    if entry is not None:
        have = entry.get("repo") or None
        if repo and have and repo != have:
            raise plan.PlanError("kit start: %s: the project %s has the repository %s in the config"
                                 % (repo, name, have))
        repo = have or repo
    else:
        folder, new = os.path.join(io.root, name), True
        entry = old.read_old(io.conf, name, folder) or {"folder": folder}
        if repo:
            entry["repo"] = repo
        config.check({"projects": {name: entry}}, "kit start")
        _one_entry(io, user, name, entry)
    folder = io.expand(entry.get("folder") or os.path.join(io.root, name))
    if os.path.isdir(folder):
        return entry, new, None, folder
    if io.exists(folder):
        raise plan.PlanError("kit start: the folder of %s is not a folder: %s" % (name, folder))
    if repo:
        return entry, new, repo, folder
    if new:
        raise plan.PlanError("kit start: no project %s in the config and no folder %s; give owner/%s to clone it"
                             % (name, folder, name))
    raise plan.PlanError("kit start: the folder of %s is not there: %s" % (name, folder))


def _plugin_name(path):
    """the name the plugin.json at path gives, or None: read as the config is, a key named twice is a mistake"""
    try:
        name = config.read_json(path).get("name")
    except config.ConfigError:
        return None
    return name if isinstance(name, str) else None


def _agents(io, found, fields):
    """what the plugins' agents of the session are read from (split-agents-orchestrator, decisions 2, 3 and 6):
    "built", the build's list in the folder of agent-kit ([] when it is no list); "agent_files", {PLUGIN:NAME: the
    text of agents/NAME.md of the plugin's folder with its line ends as they are, or None} of each agent of the list
    and of the field plugin_agent; "plugin_names", {PLUGIN: the name its plugin.json gives, or None}. A file that
    cannot be read stops no start"""
    core = found.get(plan.CORE)
    listed = claude.built_list(io.read_as_is(os.path.join(core, claude.BUILT))) if core else []
    one = fields.get("plugin_agent")
    files, names = {}, {}
    for a in dict.fromkeys(listed + ([one] if isinstance(one, str) and config.PLUGIN_AGENT.fullmatch(one) else [])):
        p, n = a.split(":")
        if p in found:
            files[a] = io.read_as_is(os.path.join(found[p], "agents", n + ".md"))
            if p not in names:
                names[p] = _plugin_name(os.path.join(found[p], ".claude-plugin", "plugin.json"))
    return {"built": listed, "agent_files": files, "plugin_names": names}


def _one_entry(io, user, name, entry):
    """a new project names no repository and no folder that an entry of the config has: one project, one
    repository on a machine"""
    for other, have in sorted((user.get("projects") or {}).items()):
        if entry.get("repo") and have.get("repo") == entry["repo"]:
            raise plan.PlanError("kit start: the repository %s is the project %s already; kit start %s"
                                 % (entry["repo"], other, other))
        mine = io.expand(entry.get("folder") or os.path.join(io.root, name))
        if io.expand(have.get("folder") or os.path.join(io.root, other)) == mine:
            raise plan.PlanError("kit start: the folder %s is the project %s already; kit start %s"
                                 % (mine, other, other))


def _texts(io, fields):
    """{field: the text of its Markdown file} of role, system_prompt and system_prompt_append; a file that cannot be
    read stops the start. "plugins": {a plugin: {file: text}} of the system-prompt.md and agent.md a plugin has.
    And the plugins' agents of _agents"""
    found = io.plugins()
    out = dict(_agents(io, found, fields), plugins={})
    for name, folder in sorted(found.items()):
        own = {}
        for part in plan.PLUGIN_TEXTS:
            try:
                text = io.read(os.path.join(folder, part))
            except (OSError, UnicodeDecodeError):
                text = None
            if text:
                own[part] = text
        if own:
            out["plugins"][name] = own
    for field in config.FILES:
        path = fields[field]
        if path is not None:
            out[field] = _text(io, field, path)
    return out


def _text(io, field, path):
    """the text of a field's Markdown file; a file that cannot be read stops the start"""
    try:
        text = io.read(io.expand(path))
    except OSError as e:
        text, problem = None, why(e)
    except UnicodeDecodeError:
        text, problem = None, "not UTF-8 text"
    else:
        problem = "no such file"
    if text is None:
        raise plan.PlanError("kit start: %s: %s: %s" % (field, path, problem))
    return text


def _machine(io):
    """the machine's variables for GitHub as the App, from `install/gh-app.sh env`; {} when the machine has no App's
    key, or with a warning when the script fails"""
    try:
        env = {}
        for n, line in enumerate(io.machine_text().splitlines(), 1):
            if line.strip():
                if not line.startswith("export "):
                    # the line itself is not shown: it may hold the App's token
                    raise ValueError("line %d of install/gh-app.sh env is not a line of export" % n)
                try:
                    env.update(quoted.parse_q(line[len("export "):]))
                except ValueError as e:
                    raise ValueError("line %d of install/gh-app.sh env: %s" % (n, e))
        return env
    except (OSError, ValueError) as e:
        io.err.write("kit start: GitHub as the App: %s; the session goes on without it\n" % why(e))
        return {}


def _new_id(io, dry):
    """a random ID with no config, no record of an ended session and, but in a dry run, no tmux session of that
    name"""
    for _ in range(IDS_TRIED):
        sid = io.new_id()
        if not io.exists(io.session_file(sid)) and not io.exists(io.past_file(sid)) \
                and (dry or not io.has_session(sid)):
            return sid
    raise OSError("no free ID of a session in %d tries" % IDS_TRIED)


def restart(io, args, ready=None):
    """kit restart ID|PROJECT [KEYS]: a running session started anew in its own tmux session, by its project and the
    keys of its start (sessions/ID.json), with KEYS after them; --new of its start is not given again, so the
    conversation goes on: the one the session's process is in (Claude Code's file of the process), else the
    folder's last, as a start. Each check of a start comes before the session is touched. kit restart --all: each
    one when it is idle. The ID of an ended session (past/ID.json): that session brought back (back)"""
    if args[:1] == ["--all"]:
        if len(args) > 1:
            io.err.write("kit restart --all takes no other key\n")
            return 2
        return restart_all(io)
    found = tmux.sessions(io)
    if args and args[0] not in dict(found) and args[0] not in dict(found).values() \
            and past.read(io, args[0]) is not None:   # a running project's name is that project's, as before
        return back(io, args[0], args[1:])
    ids = [args[0]] if args and args[0] in dict(found) else [s for s, n in found if args and n == args[0]]
    if len(ids) != 1:
        io.err.write("kit restart: %s\n" % (
            "needs the ID of a session, or the name of a project with one session (kit list)" if not args
            else "%s has %d sessions (%s); give the ID of one" % (args[0], len(ids), ", ".join(ids)) if ids
            else "no session %s of the kit (kit list)" % args[0]))
        return 2
    sid, name = ids[0], dict(found)[ids[0]]
    try:
        doc = config.read_json(io.session_file(sid))
        keys = doc.get("keys") if isinstance(doc, dict) else None
        if keys is None or doc.get("id") != sid or doc.get("project") != name or not isinstance(keys, list) \
                or not all(isinstance(k, str) for k in keys):
            raise config.ConfigError("%s does not hold the keys of the start of %s" % (io.session_file(sid), sid))
        keys = _again(keys, sid)
    except config.ConfigError as e:
        io.err.write("kit restart: %s; stop it and start it: kit kill %s, then kit start %s\n" % (e, sid, name))
        return 1
    at = tmux.pane(io, sid)
    pid = tmux.pid(io, at) if at else None
    return start(io, [name] + keys + list(args[1:]), detached=True, again=sid, ready=ready,
                 resume=lambda folder: io.conversation(pid, folder, at) if pid else None)


def back(io, sid, keys=(), detached=True):
    """kit restart ID of a session that ended (past-sessions, decision 5): the record's project and the keys of its
    start (--new left out), KEYS after them, in a new tmux session of the same ID, not opened unless DETACHED is
    false, with --resume of its own conversation. Refused, with what to do and the record kept, when the
    conversation is gone or goes on in a running session (but with --new), when the project's folder is not the
    record's, or when tmux has a session of the ID that is not the kit's"""
    r = past.read(io, sid)
    if r is None:
        io.err.write("kit restart: no session %s of the kit (kit list)\n" % sid)
        return 2
    cid, name = r["conversation"], r["project"]
    if "--new" not in keys:
        if not os.path.isfile(past.transcript(io, r["folder"], cid)):
            io.err.write("kit restart: the conversation of %s is no longer on the machine (Claude Code removes those "
                         "older than cleanupPeriodDays, 30 days by default); start the project anew: kit start %s\n"
                         % (sid, name))
            return 1
        for other, _ in tmux.sessions(io):
            if past.current(io, other) == cid:
                io.err.write("kit restart: the conversation of %s goes on in the session %s; open it: kit attach %s\n"
                             % (sid, other, other))
                return 1
    if io.has_session(sid):
        io.err.write("kit restart: tmux has a session %s that is not the kit's; rename it, then bring %s back: tmux "
                     "rename-session -t %s NAME\n" % (sid, sid, sid))
        return 1
    try:
        again = _again(r["keys"], sid)
    except config.ConfigError as e:
        io.err.write("kit restart: %s; start the project anew: kit start %s\n" % (e, name))
        return 1

    def resume(folder):
        if os.path.realpath(folder) != os.path.realpath(r["folder"]):
            raise plan.PlanError("kit start: %s worked in %s, and the project %s is now in %s; its conversation is "
                                 "found by its folder: start the project there: kit start %s"
                                 % (sid, r["folder"], name, folder, name))
        return cid
    return start(io, [name] + again + list(keys), detached=detached, back=sid, resume=resume)


def choose(io):
    """kit start with no word (past-sessions, decision 6): the running sessions and the ended ones; on a terminal
    numbered, and the one whose number is answered opened, or brought back and opened; Enter alone, q or the end of
    the input does nothing, exit 0; Ctrl-C, exit 130. With no terminal the list and the usage, exit 2. On the control
    centre the sessions of its hosts too, the column MACHINE first (decisions 9 and 10): one of a host is opened
    there, or brought back there and opened"""
    tmux.sweep(io)
    found = tmux.sessions(io)
    rows, lines, centre = hosts.here(io, found, past.shown(io, [s for s, _ in found])), [], hosts.on(io)
    if centre:
        far, lines = hosts.gather(io)
        rows += far
    rows = [r for part in hosts.ordered(rows) for r in part]
    cells = [((r["machine"],) if centre else ()) + (r["id"], r["project"], r["agent"] or "-", "running", r["words"])
             if r["state"] == "running" else ((r["machine"],) if centre else ()) + (
             r["id"], tmux.short(r["project"]), r["agent"] or "-", "ended " + hosts.shown_time(r), r["words"])
             for r in rows]
    head = (("MACHINE",) if centre else ()) + ("ID", "PROJECT", "AGENT", "STATE", "FIRST WORDS")
    unread = "".join(line + "\n" for line in ["not read:"] + lines) if lines else ""
    usage = "kit start: the project's name is missing: kit start PROJECT, or owner/name to clone it\n"
    if not io.tty():
        io.out.write(("".join(line + "\n" for line in tmux.table(head, cells)) if rows else "") + unread)
        io.err.write(usage + ("open one of those: kit attach ID; bring an ended one back: kit restart ID\n"
                              if rows else ""))
        return 2
    if not rows:
        io.err.write(unread + usage)
        return 2
    io.out.write("the sessions started before:\n%s\n%sopen one: its number, then Enter; Enter alone: none\n> "
                 % ("\n".join(tmux.table(head, cells, numbered=True)), unread))
    io.out.flush()
    try:
        answer = io.inp.readline()
    except (KeyboardInterrupt, EOFError) as e:
        io.out.write("\n")
        return 130 if isinstance(e, KeyboardInterrupt) else 0
    if not answer:   # the end of the input: Ctrl-D
        io.out.write("\n")
        return 0
    answer = answer.strip()
    if answer.lower() in ("", "q"):
        return 0
    if not (answer.isdigit() and 1 <= int(answer) <= len(rows)):
        io.err.write("kit start: %s is no number of the list\n" % answer)
        return 2
    r = rows[int(answer) - 1]
    if r["host"] is not None:
        return hosts.open_on(io, r) if r["state"] == "running" else hosts.back_on(io, r)
    return tmux.open_session(io, r["id"]) if r["state"] == "running" else back(io, r["id"], detached=False)


def shows(screen):
    """what a pane of Claude Code shows (kit-update, decision 3): the kind of a question it waits on, "idle" (its
    prompt in its box, a line of RULE right above and right below, and no work going on) or "busy". A tool's
    question (1. Yes) and a choice of Claude Code's own have the mark of the prompt too, not in that box"""
    for kind, marks in WAITS:
        if any(m in screen for m in marks):
            return kind
    lines = screen.splitlines()
    rules = [i for i, line in enumerate(lines) if _rule(line)]
    under = lines[rules[-1] + 1:] if rules else []
    if any(m in line for line in under for m in CHOICE):
        return "choice"
    if _prompt(lines) is None or BUSY in screen or any(BACKGROUND.search(line) for line in under):
        return "busy"
    return "idle"


def _rule(line):
    """a line of the prompt's box: of RULE, with the session's name in it or not (the line above the prompt of a
    session started with --name: "──── kit-test-kin7-dev ─", 2.1.337)"""
    s = line.strip()
    return s.startswith(RULE * 3) and s.endswith(RULE)


def _prompt(lines):
    """the index of the line of Claude Code's prompt in its box; None when the screen has none. A choice numbered
    in the box (1. Yes) is none"""
    for i in range(1, len(lines) - 1):
        line = lines[i]
        if line.startswith(PROMPT) and _rule(lines[i - 1]) and _rule(lines[i + 1]) \
                and not re.match(r"\d+\.", line[len(PROMPT):].strip()):
            return i
    return None


def typed(line):
    """whether a line of the prompt, read with its colours (capture-pane -e), holds text a person typed: a visible
    character after the mark that is not dim. Claude Code shows its hint in an empty prompt dim (Try "...",
    2.1.337, read on the staging on 2026-12-06), a draft not"""
    rest, dim = line.split(PROMPT, 1)[1] if PROMPT in line else "", False
    at = 0
    for m in list(SGR.finditer(rest)) + [None]:
        text = rest[at:m.start() if m else len(rest)]
        if not dim and ESCAPE.sub("", text).strip(" \u00a0\t"):
            return True
        if m is None:
            break
        dim = _dim(m.group(1), dim)
        if dim is None:
            return True                 # a code not understood: taken for typed, so nothing is lost
        at = m.end()
    return False


def _dim(params, dim):
    """the dim state after the parameters of an SGR: 2 sets it, 22 and 0 clear it; the arguments of a colour
    (38, 48, 58: 5;N or 2;R;G;B, or in one parameter with colons) are skipped. None when one is not understood"""
    ps, i = (params or "0").split(";"), 0
    while i < len(ps):
        p = ps[i]
        if p in ("38", "48", "58"):
            step = {"5": 3, "2": 5}.get(ps[i + 1] if i + 1 < len(ps) else "")
            if step is None or i + step > len(ps):
                return None
            i += step
            continue
        head = p.split(":")[0]
        if not head.isdigit() and head != "":
            return None
        if ":" not in p and head in ("", "0", "22"):
            dim = False
        elif ":" not in p and head == "2":
            dim = True
        i += 1
    return dim


def idle(io, sid):
    """whether the pane kit run ID was started in shows Claude Code idle twice, IDLE_PAUSE apart, with the same
    prompt line and nothing typed in it: a draft is not lost by a restart; and Claude Code's file of the pane's
    process, when there is one, says idle too at each read. None when the session has no such pane"""
    pane = tmux.pane(io, sid)
    if pane is None:
        return None
    pid = tmux.pid(io, pane)
    seen = []
    for n in range(2):
        if n:
            io.pause(IDLE_PAUSE)
        if not _calm(io, pid):
            return False
        rc, screen, _ = io.tmux(["capture-pane", "-p", "-e", "-t", pane])
        lines = screen.splitlines()
        plain = [ESCAPE.sub("", line) for line in lines]
        if rc != 0 or shows("\n".join(plain)) != "idle":
            return False
        at = _prompt(plain)
        if typed(lines[at]):
            return False
        seen.append(plain[at].rstrip())
    return seen[0] == seen[1]


def _calm(io, pid):
    """Claude Code's own word on its process: idle, or no word (no file of it, or no status in it that is a word).
    It says busy, waiting (on a question) and shell (a shell in the background) too, and idle with a draft typed,
    which only the screen shows (read on the staging on 2026-12-06, 2.1.337); a word not known is not idle"""
    status = (io.process(pid) or {}).get("status") if pid else None
    return not isinstance(status, str) or status == "idle"


def restart_all(io, rounds=ALL_ROUNDS):
    """kit restart --all, the update's last step (kit-update, decision 5): each running session of the kit started
    anew when its pane shows it idle, all looked at together, ALL_PAUSE seconds apart, ROUNDS times; a session busy
    to the end is named with the command that does it later, and so is the session this runs in, busy with this.
    Exit 0 when each was started anew, else 1"""
    own = io.environ.get(plan.SESSION_VAR)
    found = tmux.sessions(io)
    if not found:
        io.out.write("kit restart: no session of the kit is running\n")
        return 0
    pending, left = [s for s, _ in found if s != own], [s for s, _ in found if s == own]
    if pending:
        io.out.write("kit restart: %d session(s), each started anew when it is idle, waited for up to %d minutes\n"
                     % (len(pending), round(rounds * ALL_PAUSE / 60)))
    for n in range(rounds):
        if not pending:
            break
        if n:
            io.pause(ALL_PAUSE)
        for sid in list(pending):
            state = idle(io, sid)
            if state is False:
                continue
            if state is None and sid not in dict(tmux.sessions(io)):
                pending.remove(sid)
                continue                       # stopped meanwhile: nothing to start anew
            # read once more right before the respawn: the start's checks and its preparing take a while
            rc = restart(io, [sid], ready=lambda s=sid: idle(io, s) is True)
            if rc == NOT_IDLE:
                continue
            pending.remove(sid)
            if rc != 0:
                left.append(sid)
    for sid in left:
        if sid == own:
            io.err.write("kit restart: %s is the session this runs in; start it anew after this: kit restart %s\n"
                         % (sid, sid))
        else:
            io.err.write("kit restart: %s was not started anew (the message above says why)\n" % sid)
    for sid in pending:
        io.err.write("kit restart: %s was not idle all the time (at work, at a question, or a message typed and not "
                     "sent); start it anew when it is idle: kit restart %s\n" % (sid, sid))
    return 1 if pending or left else 0


def _again(keys, sid):
    """the keys of a start, for its restart: --new is left out, and --window N, a key that is gone, is --compact N,
    which compacts at the same size (the soft window in place of the hard one: /autocompact in the session moves
    it). Of several keys of the size the last is the session's, as in a start, and it alone is kept; a size under
    the least of --compact has no key in its place"""
    out, i, size = [], 0, None
    while i < len(keys):
        k, v = keys[i], keys[i + 1:i + 2]
        i += 1 + (k in plan.VALUED)
        if k in ("--window", "--compact"):
            size = (k, v)
        elif k in plan.VALUED:
            out += [k] + v
        elif k != "--new":
            out.append(k)
    if size is None:
        return out
    k, v = size
    if v and v[0] != "default" and plan.tokens(v[0]) < config.COMPACT_MIN:
        raise config.ConfigError("%s was started with %s %s, and --compact takes %d at least"
                                 % (sid, k, v[0], config.COMPACT_MIN))
    return out + ["--compact"] + v


def own(io, folder, agent, sid=None):
    """the conversation a start of the agent in the folder goes on with: the ID of the one written last among those
    the kit knows as this agent's (an ended session's record, or the file of a session that is not running), which
    no running session is in; else True, the folder's last one by --continue, when the kit knows nothing of that one
    (begun before the records, or outside the kit); else False, a new one: the folder's last conversation is another
    agent's, or a running session is in it. Two agents of one folder each keep their own (the owner's word,
    2026-12-09: a project set to dev went on in the designer's conversation and worked as the designer)."""
    whose, taken = {}, set()
    for r in past.records(io):
        if r["folder"] == folder:
            whose.setdefault(r["conversation"], r["agent"])
    try:
        names = sorted(os.listdir(io.sessions))
    except OSError:
        names = []
    live = None
    for n in names:
        other = n[:-len(".json")]
        if not n.endswith(".json") or other == sid:
            continue
        doc = past.config_of(io, other)
        cid = past.current(io, other) if doc and doc["folder"] == folder else None
        if cid is None:
            continue
        whose[cid] = past.agent_of(doc)
        if live is None:   # tmux is asked only when a session's file names a conversation of this folder
            found = tmux.running(io)
            live = False if found is None else {s for s, _ in found}
        if live is False or other in live:   # tmux could not be read: each such session is taken for running
            taken.add(cid)
    chats = io.chats_by_age(folder)
    for cid in chats:
        if cid in whose and whose[cid] == agent and cid not in taken:
            return cid
    return bool(chats) and chats[0] not in whose


def start(io, args, detached=False, task=None, made=None, again=None, ready=None, resume=None, back=None,
          only=None):
    """kit start; detached: the session is started and not opened, for kit autostart; task: (the first message, the
    task's PROJECT/ID) of a session started for a task, by kit task give, and then, to go on with a conversation
    that asked, (the conversation's ID, the message that answers it): used when the folder still has it; made: a
    function called with the session's ID when every check has passed, before the first write; again: the ID of a
    running session of the project, which is started anew in its own tmux session, for kit restart; ready: asked
    before the first write, and when it says no, nothing is done and the code is NOT_IDLE; resume: by the
    session's folder, the ID of the conversation it goes on with, unless the keys have --new; back: the ID of an
    ended session, started again under it in a new tmux session, for kit restart; only: a function given the
    session's config when every check has passed, in place of the start: nothing is written and no session is
    made, for kit wrap. With no word at all: choose"""
    if not args and again is None and back is None and task is None:
        return choose(io)
    said = "restart" if again or back else "start"
    known = KNOWN in args    # only a project of the config (the centre's MCP server, panel-orchestrator R11)
    args = [a for a in args if a != KNOWN]
    try:
        name, repo, layer, given, dry, fresh = plan.parse_start(args)
        user, kit, first, moves = _user(io)
        entry, new, clone, folder = _project(io, user, name, repo, known)
        fields = config.fields(kit, user, name, layer, io.agent, io.agent_files, entry if new else None)
        texts = _texts(io, config.over(fields, layer))
        texts["subagents"] = plan.subagents(
            config.over(fields, layer), lambda n: config.agent(user, n, io.agent, io.agent_files()),
            lambda path: _text(io, "subagents: role", path))
        planned = dict(entry, folder=folder)
        if clone:
            planned["repo"] = clone
        machine = _machine(io)
        found = io.plugins()
        engine = plan.fields_of(fields, layer)["engine"]
        if task and engine != "claude":
            raise plan.PlanError("kit task give: the engine %s of the agent takes no task yet; give it by hand"
                                 % engine)
        sid = again or back or _new_id(io, dry)
        goes_on = False if fresh else resume(folder) or io.talked(folder) if resume \
            else own(io, folder, plan.fields_of(fields, layer)["agent"], sid)
        doc = engines.make(name, planned, fields, sid, found, layer, given, machine, goes_on, texts,
                           io.mcp_file(sid), io.engines, kit["session"])
        if task:
            asked = len(task) == 4 and io.kept(folder, task[2])
            doc = plan.tasked(doc, task[3], task[1], task[2]) if asked else plan.tasked(doc, *task[:2])
    except (config.ConfigError, plan.PlanError) as e:
        text = str(e)
        if (again or back) and text.startswith("kit start: "):
            text = "kit restart: " + text[len("kit start: "):]
        io.err.write("%s\n" % text)
        return 2
    except OSError as e:
        io.err.write("kit %s: %s\n" % (said, why(e)))
        return 1
    if only is not None:
        return only(doc)
    words = tmux.new_session(doc["id"], name, io.python, io.main)
    if again:
        at = tmux.pane(io, again)
        if at is None:
            io.err.write("kit restart: the session %s has no pane that runs the kit's command; stop it and start "
                         "it: kit kill %s, then kit start %s\n" % (again, again, name))
            return 1
        words = tmux.respawn(at, again, io.python, io.main)
    lack = io.unready()
    if dry:
        todo = ([{"prepare": lack, "by": "install/setup.sh --prepare"}] if lack else []) + ([{"copy": config.DEFAULTS, "to": io.config}] if first else []) + \
               ([_migrated(io, moves)] if moves else []) + \
               ([{"clone": clone, "into": folder}] if clone else []) + \
               ([{"add": name, "to": io.config, "entry": plan.shown(entry)}] if new else []) + \
               ([{"write": doc["mcp"]["file"]}] if doc["mcp"] else []) + \
               [{"write": x["file"]} for x in doc.get("files", ())] + \
               [{"trust": folder, "in": io.claude_state}] + \
               [{"write": io.session_file(doc["id"])}, {"tmux": words, "in": folder}] + \
               ([{"remove": io.past_file(back)}] if back else [])
        io.out.write(json.dumps(plan.shown(doc), indent=2, ensure_ascii=False) + "\n")
        # why the agent of plugin_agent is not taken: said here alone, never kept in the session's document
        f = doc["config"]
        reason = claude.not_taken(f, texts) if f["engine"] == "claude" and f.get("plugin_agent") else None
        if reason:
            io.err.write("kit start --dry-run: plugin_agent %s is not taken: %s\n" % (f["plugin_agent"], reason))
        for t in todo:
            io.err.write("kit %s --dry-run: would %s\n" % (said, json.dumps(t, ensure_ascii=False)))
        beside = [r for r in mcpfiles.held(io, doc["config"], folder) if r[1] != "config"] \
            if doc["config"].get("engine") == "claude" else []
        if beside:
            io.err.write("kit %s --dry-run: Claude Code's files hold MCP servers beside the config's: %s\n"
                         % (said, ", ".join("%s (%s)" % (mcpfiles.shown(n), scope) for n, scope, _ in beside)))
        return 0
    if lack and not _prepared(io, name, lack):
        return 1
    if ready is not None and not ready():
        return NOT_IDLE
    if made:
        made(sid)
    return _do(io, doc, words, machine, first, clone, entry if new else None, kit, detached, again, back,
               goes_on if isinstance(goes_on, str) else None)


def _trust(io, folder):
    """the folder marked trusted in ~/.claude.json (projects[FOLDER].hasTrustDialogAccepted), so the session does not
    wait unseen on Claude Code's question; the other keys kept. The change, or None when there was nothing to do or
    the file is not a JSON object (then said)"""
    text = io.read(io.claude_state)
    try:
        doc = {} if text is None else json.loads(text)
        projects = doc.setdefault("projects", {})
        entry = projects.setdefault(folder, {})
        if not (isinstance(doc, dict) and isinstance(projects, dict) and isinstance(entry, dict)):
            raise ValueError
    except (ValueError, AttributeError):
        io.err.write("kit start: %s is not plain JSON; %s not marked trusted: the session may wait on Claude Code's "
                     "question\n" % (io.claude_state, folder))
        return None
    if entry.get("hasTrustDialogAccepted") is True:
        return None
    entry["hasTrustDialogAccepted"] = True
    io.put(io.claude_state, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    io.err.write("kit start: %s marked trusted in %s\n" % (folder, io.claude_state))
    return {"trust": folder, "in": io.claude_state}


def _watch(io, sid, folder, said="start"):
    """a session nobody opens, looked at until it shows its prompt or a question: the trust mark written again when
    another writer of ~/.claude.json took it away, and a question said with the command that opens it. The changes
    and what was seen, for the log"""
    out = []
    for _ in range(WATCH_TRIES):
        io.pause(WATCH_PAUSE)
        rc, screen, _ = io.tmux(["capture-pane", "-p", "-t", "=%s:" % sid])
        if rc != 0:
            return out
        seen = shows(screen)
        if seen not in ("idle", "busy"):
            if seen == "trust":
                again = _trust(io, folder)
                if again:
                    out.append(dict(again, again=True))
            io.err.write("kit %s: session %s waits on %s; answer it: kit attach %s\n"
                         % (said, sid, ASKED[seen], sid))
            return out + [{"waits": seen, "id": sid}]
        if seen == "idle":
            break
    again = _trust(io, folder)          # the mark read once more: another writer may have taken it meanwhile
    return out + ([dict(again, again=True)] if again else [])


def _prepared(io, name, lack):
    """the machine made ready by install/setup.sh --prepare, as kit setup does it, except the command kit, the line of
    ~/.bashrc and the unit: whether the start goes on. Its run is in kit.log"""
    io.err.write("kit start: the machine is not ready (%s): preparing it\n" % ", ".join(lack))
    rc = io.prepare()
    still = io.unready() if rc == 0 else lack
    record = {"command": "start", "project": name, "prepare": lack, "exit": rc}
    if rc != 0 or still:
        record["error"] = "kit start: the machine is not ready (%s); no session started" % ", ".join(still)
        io.err.write(record["error"] + "\n")
    io.log(record)
    return "error" not in record


def _migrated(io, moves):
    """the change of the config's migration, as the log and --dry-run show it"""
    return {"migrate": io.config, "keep": config.KEPT % (io.config, moves[0]["version"]),
            "changes": plan.shown(moves)}


def _do(io, doc, words, machine, first, clone, new_entry, kit, detached, again=None, back=None, cid=None):
    """the writes and the tmux session, in this order; the log gets each change done, whole, and the error that
    stopped the start. again: the session's own files are written over, and its pane is started anew; back: the
    record of the ended session is removed once its tmux session runs; cid: the conversation the session goes on
    with, written as the hook writes it, so a session that ends before its hook ran is kept as ended too"""
    sid, name, folder, done = doc["id"], doc["project"], doc["folder"], []
    said = "restart" if again or back else "start"
    record = {"command": said, "project": name, "id": sid, "session": plan.shown(doc)}
    try:
        if first and config.first_config(io.config):
            done.append({"copy": config.DEFAULTS, "to": io.config, "content": plan.shown(config.defaults())})
        moves = [] if first else config.upgrade(io.config, kit)
        if moves:
            done.append(_migrated(io, moves))
        if clone:
            # gh as the App when the machine has its key: only the machine's variables, not the session's
            genv = run.child_env(io.environ, {"env": machine})   # as github_env(), with the variables read already
            if not io.github(genv):
                if not io.tty() or io.github_login(genv) != 0 or not io.github(genv):
                    raise OSError(NO_GITHUB % (clone, folder))
                done.append({"github": "signed in", "for": clone})
            rc = io.clone(clone, folder, genv)
            if rc != 0:
                raise OSError("gh repo clone %s %s: exit code %d" % (clone, folder, rc))
            done.append({"clone": clone, "into": folder})
        if new_entry is not None:
            saved = config.add_project(io.config, name, new_entry)
            done.append({"add": name, "to": io.config, "entry": plan.shown(saved)})
        if doc["mcp"]:
            config.write(doc["mcp"]["file"], doc["mcp"]["content"])
            done.append({"write": doc["mcp"]["file"], "content": plan.shown(doc["mcp"]["content"])})
        for x in doc.get("files", ()):
            files.put(x["file"], x["text"].encode("utf-8"))
            done.append({"write": x["file"], "content": x["text"]})
        trusted = _trust(io, folder)
        if trusted:
            done.append(trusted)
        config.write(io.session_file(sid), plan.kept(doc))
        done.append({"write": io.session_file(sid), "content": "session"})
        if cid:
            io.put(io.conversation_file(sid), cid + "\n")
            done.append({"write": io.conversation_file(sid), "content": cid})
        rc, _, err = io.tmux(words, cwd=folder)
        if rc != 0:
            raise OSError("tmux: %s" % (err.strip() or "exit code %d" % rc))
        done.append({"tmux": words, "in": folder})
        if again and not doc["mcp"] and io.remove(io.mcp_file(sid)):
            done.append({"removed": io.mcp_file(sid)})      # the servers of the start before: the new one has none
        if back and io.remove(io.past_file(sid)):
            done.append({"removed": io.past_file(sid)})     # it runs again: no longer an ended one
        if detached or not (io.tty() or io.environ.get("TMUX")):
            done += _watch(io, sid, folder, said)
    except (config.ConfigError, OSError) as e:
        record["error"] = "kit %s: %s" % (said, why(e))
        io.err.write(record["error"] + "\n")
        return 1
    finally:
        record["changes"] = done
        io.log(record)
    return tmux.open_session(io, sid, started=True, detached=detached,
                             word="restarted" if again else "brought back" if back else "started")
