"""agents.py - the agents and the tasks of one machine, through the kit that is there: the sessions listed (kit
list --json: the running ones and the ended ones), one started (kit start PROJECT --agent NAME --new), one stopped (kit kill ID), one started anew (kit restart
ID), its conversation read (kit chat ID) and a message sent to it when it is idle (kit say ID -); the tasks of its projects listed
(kit task list --json), one added (kit task add), a task that asked answered (kit task answer), the open tasks of a
project worked one after another (kit task run). These are all the centre can ask of a machine's kit: the scripts are
fixed texts, and what the asker gives (a project, an agent, an ID) goes in only after it matched a narrow pattern, so
no text of his is ever read by a shell as a command. A free text of his (a goal, an answer) goes as base64, which
has no character a shell reads, and the kit takes it from its input.

The machine is reached by `run`, a function given by the caller: run(script) or run(script, tail) -> the answer of
reach.run or of incus.run_as_user ({"ok": true, "return": the exit code, "output": the end of what was written, tail
characters of it} or {"ok": false, "error"}). The scripts hold no single quote: in a machine of Incus they go inside
one pair. Never raises. What a machine's kit says of its tasks is shown, never run: each value is checked first.

A started session is not opened: the kit attaches only on a terminal, and the script has none. The owner opens it on
the machine (kit attach ID), or by Remote Control when the machine is signed in to Claude. The sign-in is the owner's:
nothing here gives a machine a token."""
import base64, json, os, re

PROJECT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")                       # a folder under the projects' root
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")   # owner/name on GitHub
AGENT_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
ID_RE = re.compile(r"[a-z0-9]{4}")
ROW_RE = re.compile(r"([a-z0-9]{4})\s+(\S+)")
NO_KIT = 5
WAIT = 300   # seconds a start may take: a repository cloned
NO_END = "%s did not end in the time the centre waits; it may still run there: read the list again in a moment"
KIT = '"$HOME/.agent-kit/bin/kit"'
HEAD = 'cd || exit 2; test -x %s || { echo "the kit is not on the machine: install it first"; exit %d; }; ' % (KIT, NO_KIT)
# the running sessions and the ended ones (past-sessions); a kit before it has no --json, and its text gives the
# running ones. Only this machine's: on the centre the text of kit list has the hosts' sessions too
LIST = HEAD + KIT + " list --json </dev/null 2>/dev/null || " + KIT + " list </dev/null 2>&1"
LIST_TAIL = 400000    # characters read of the list: the running sessions and 20 ended ones, and more
NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")      # a project of a session, as the kit names it
AGENT_NAME_RE = re.compile(r"[A-Za-z0-9._:/-]{1,64}")          # an agent of a session, any the kit takes
WHEN_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+-]{8,30}")   # when a session ended, ISO
WORDS_MAX = 120       # characters of the first words of an ended session
START = HEAD + '%(mkdir)s' + KIT + " start %(project)s%(agent)s --new%(known)s </dev/null 2>&1"
MKDIR = 'mkdir -p "${AGENT_KIT_ROOT:-$HOME}/%s" || exit 2; '
STOP = HEAD + KIT + " kill %s </dev/null 2>&1"
TASK_STATES = ("open", "given", "asked", "done", "failed", "broken")
TASKS_TAIL = 400000   # characters read of a list of tasks: more than the kit's whole list has (tasks.LIST_MAX)
TEXT_MAX = 40000      # bytes of a goal or an answer: with the script around it, one word of a command line
TASKS = HEAD + KIT + " task list --json </dev/null 2>&1"
OLDER = ("usage: kit COMMAND", "usage: kit task COMMAND")   # the first line of the usage a kit prints for a command it does not know
TEXT = "printf %%s %s | base64 -d | "
TASK_ADD = HEAD + TEXT + KIT + " task add %s - 2>&1"
TASK_ANSWER = HEAD + TEXT + KIT + " task answer %s %d - 2>&1"
TASK_RUN = HEAD + KIT + " task run %s %s </dev/null 2>&1"
SHOW_TAIL = 60000     # characters read of a task's file: its end, where the session's answer is
TASK_SHOW = HEAD + KIT + " task show %s %d </dev/null 2>&1"
TASK_GIVE = HEAD + KIT + " task give %s %d %s </dev/null 2>&1"
TASK_DROP = HEAD + KIT + " task drop %s %d </dev/null 2>&1"
WORD = ' "$(printf %%s %s | base64 -d)"'   # a text of one line as one word of a command: the shell does not read it again
LABEL_MAX, FILE_MAX = 50, 250
TASK_ISSUES = HEAD + KIT + " task import %s --issues%s%s </dev/null 2>&1"
TASK_BOXES = HEAD + KIT + " task import %s%s </dev/null 2>&1"
RESTART = HEAD + KIT + " restart %s </dev/null 2>&1"
CHAT = HEAD + KIT + " chat %s%s </dev/null 2>&1"
SAY = HEAD + TEXT + KIT + " say %s - 2>&1"
CHAT_TAIL = 2500000   # characters read of a conversation: more than kit chat prints (200 messages of 10,000)
AFTER_RE = re.compile(r"[A-Za-z0-9-]{1,64}:[0-9]{1,15}")    # a conversation and the byte the last read gave
CONVERSATION_RE = re.compile(r"[A-Za-z0-9-]{1,64}")
STATE_RE = re.compile(r"[a-z_]{1,20}")
NOT_IDLE = 75         # kit say: the session was not idle, nothing was typed
AUTOSTARTS = HEAD + KIT + " autostart list --json </dev/null 2>&1"
AUTOSTART_SET = HEAD + KIT + " autostart %s %s%s </dev/null 2>&1"
AUTOSTART_RUN = HEAD + KIT + " autostart </dev/null 2>&1"
AUTOSTART_OLDER = "kit autostart: unknown option list"   # the refusal of a kit older than kit autostart list


def known(kit):
    """the agents of the centre's own copy of the kit, for the page's list: the machine's kit may have others"""
    try:
        names = [x[:-5] for x in os.listdir(os.path.join(kit, "content", "agents")) if x.endswith(".json")]
    except OSError:
        return []
    return sorted(n for n in names if AGENT_RE.fullmatch(n))


def refused(text):
    return {"ok": False, "invalid": True, "error": text}


def _last(text):
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return lines[-1][:300] if lines else ""


def _ran(got, what):
    """the answer of a start or a stop: a kit that said no is an answer too ("return" not 0, "output" says why)"""
    if not got["ok"]:
        return got
    if not isinstance(got.get("return"), int):
        return {"ok": False, "error": NO_END % what}
    if got.get("return") == NO_KIT:
        return {"ok": False, "error": "the kit is not on the machine: install it first"}
    return {"ok": True, "done": True, "return": got.get("return"), "output": got.get("output", ""),
            "said": "" if got.get("return") == 0 else (_last(got.get("output")) or "%s: exit code %s" % (what, got.get("return")))}


def _plain(text, most):
    """a text of the machine with no character that is not printable (a terminal reads none of it), cut"""
    return "".join(c for c in text if c.isprintable())[:most] if isinstance(text, str) else ""


def _listed(output):
    """(the running sessions, the ended ones) of the line of kit list --json, each value checked and the rest
    dropped; None when the output has no such line (a kit before it printed its text)"""
    try:
        doc = json.loads(next(x for x in reversed(output.strip().splitlines()) if x.startswith("{")))
    except (ValueError, StopIteration):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("running"), list):
        return None

    def one(x, ended):
        if not (isinstance(x, dict) and isinstance(x.get("id"), str) and ID_RE.fullmatch(x["id"])
                and isinstance(x.get("project"), str) and NAME_RE.fullmatch(x["project"])):
            return None
        agent = x.get("agent") if isinstance(x.get("agent"), str) and AGENT_NAME_RE.fullmatch(x["agent"]) else None
        row = {"id": x["id"], "project": x["project"], "agent": agent}
        if ended:
            if not (isinstance(x.get("ended"), str) and WHEN_RE.fullmatch(x["ended"])):
                return None
            row.update(ended=x["ended"], words=_plain(x.get("words"), WORDS_MAX))
        return row
    ended = doc.get("ended") if isinstance(doc.get("ended"), list) else []
    return ([r for r in (one(x, False) for x in doc["running"]) if r],
            [r for r in (one(x, True) for x in ended) if r])


def sessions(run):
    """{"ok": true, "kit": whether the kit is there, "sessions": [{"id", "project", "agent"}], "ended": [{"id",
    "project", "agent", "ended", "words"}]}: the running sessions and the ended ones, the newest first, which kit
    restart ID brings back. A kit before past-sessions gives its running ones only, with no agent"""
    got = run(LIST, LIST_TAIL)
    if not got["ok"]:
        return got
    if not isinstance(got.get("return"), int):
        return {"ok": False, "error": NO_END % "kit list"}
    if got.get("return") == NO_KIT:
        return {"ok": True, "kit": False, "sessions": [], "ended": []}
    if got.get("return") != 0:
        return {"ok": False, "error": _last(got.get("output")) or "kit list: exit code %s" % got.get("return")}
    listed = _listed(got.get("output", ""))
    if listed is not None:
        return {"ok": True, "kit": True, "sessions": listed[0], "ended": listed[1]}
    rows = [ROW_RE.fullmatch(x.strip()) for x in got.get("output", "").splitlines()]
    return {"ok": True, "kit": True, "sessions": [{"id": m.group(1), "project": m.group(2), "agent": None}
                                                  for m in rows if m], "ended": []}


def start(run, project, agent="", known=False):
    """a new session of the project. project: a plain name (its folder under the projects' root is made when it is
    not there) or owner/name (the kit clones it: the machine must be signed in to GitHub); agent: an agent of the
    kit, or "" for the project's own. The folder ROOT/NAME is made even when the machine's config keeps that
    project in another folder: then it stays empty, and the kit uses its own. known: only a project of the
    machine's config, by its name there (kit start --known): no folder made, no owner/name"""
    if known and not _a_project(project):
        return refused("the project: the name of a project of the machine's config")
    if not isinstance(project, str) or not (PROJECT_RE.fullmatch(project) or REPO_RE.fullmatch(project)) \
            or project.endswith(".git") or ".." in project:
        return refused("the project: a name of letters, digits, dot, dash and underscore, or owner/name on GitHub")
    if not isinstance(agent, str) or (agent and not AGENT_RE.fullmatch(agent)):
        return refused("the agent: a name of small letters, digits and dashes")
    script = START % {"mkdir": "" if "/" in project or known else MKDIR % project, "project": project,
                      "agent": " --agent " + agent if agent else "", "known": " --known" if known else ""}
    return _ran(run(script), "kit start")


def stop(run, sid):
    """the session stopped: its tmux session ends, the conversation stays on the machine"""
    if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
        return refused("the session: its ID of four letters and digits")
    return _ran(run(STOP % sid), "kit kill")


def restart(run, sid):
    """the session started anew in its own tmux session, with its conversation; a tool call at work is ended"""
    if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
        return refused("the session: its ID of four letters and digits")
    return _ran(run(RESTART % sid), "kit restart")


def _said(m):
    """one message of kit chat's output, each value checked, or None"""
    if not isinstance(m, dict) or m.get("who") not in ("you", "agent") or not _big(m.get("at")):
        return None
    tools = m.get("tools") if isinstance(m.get("tools"), list) else []
    return {"at": m["at"], "who": m["who"], "text": _text(m.get("text"), 10000),
            "tools": [x[:200] for x in tools[:100] if isinstance(x, str)],
            "pictures": m["pictures"] if _count(m.get("pictures")) else 0, "cut": m.get("cut") is True,
            "time": _text(m.get("time"), 40)}


def _big(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10 ** 15


def chat(run, sid, after=""):
    """the session's conversation as kit chat reads it: {"ok": true, "return": 0, "messages": [{"at", "who", "text",
    "tools", "pictures", "cut", "time"}], "conversation", "state", "next", "more"}; after: "CONVERSATION:N" of the
    last read, so only what is new is read. A kit that said no is an answer with its words ("return", "said"); a
    kit too old for kit chat is said so"""
    if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
        return refused("the session: its ID of four letters and digits")
    if not isinstance(after, str) or (after and not AFTER_RE.fullmatch(after)):
        return refused("after: CONVERSATION:N, as the last read gave it")
    got = _ran(run(CHAT % (sid, " --after " + after if after else ""), CHAT_TAIL), "kit chat")
    if not got["ok"] or got["return"] != 0:
        if got.get("ok") and "kit: unknown command chat" in got.get("output", ""):
            return {"ok": False, "error": "the kit there has no chat yet: update it"}
        return got
    rows = []
    for x in got.pop("output").splitlines():   # the first line may be cut by the tail: what is not JSON is left
        try:
            rows.append(json.loads(x))
        except ValueError:
            continue
    head = rows.pop() if rows and isinstance(rows[-1], dict) and "session" in rows[-1] else None
    if head is None:
        return {"ok": False, "error": "the kit's answer is not read: it has no last line of the conversation"}
    cid, state = head.get("conversation"), head.get("state")
    messages = [m for m in map(_said, rows) if m]
    more = head["more"] if _count(head.get("more")) else 0
    if _count(head.get("count")) and head["count"] > len(messages):   # lines the tail cut, or not of the kit's form
        more += head["count"] - len(messages)
    return dict(got, messages=messages,
                conversation=cid if isinstance(cid, str) and CONVERSATION_RE.fullmatch(cid) else None,
                state=state if isinstance(state, str) and STATE_RE.fullmatch(state) else None,
                next=head["next"] if _big(head.get("next")) else 0, more=more)


def say(run, sid, text):
    """the text typed into the session and sent, only when it is idle: "return" 0 sent, NOT_IDLE nothing typed"""
    if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
        return refused("the session: its ID of four letters and digits")
    words, no = _words(text, "the message")
    return no or _ran(run(SAY % (words, sid)), "kit say")


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10 ** 9


def _text(v, most):
    return v[:most] if isinstance(v, str) else ""


def _projects(doc):
    """the projects of a kit's list of tasks, each value checked: a project or a task not in the kit's form is left out"""
    out = []
    for p in doc.get("projects") if isinstance(doc, dict) and isinstance(doc.get("projects"), list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("project"), str) or not PROJECT_RE.fullmatch(p["project"]):
            continue
        rows = []
        for t in p.get("tasks") if isinstance(p.get("tasks"), list) else []:
            if not isinstance(t, dict) or not _count(t.get("id")) or t.get("state") not in TASK_STATES:
                continue
            row = {"id": t["id"], "state": t["state"], "agent": _text(t.get("agent"), 64), "goal": _text(t.get("goal"), 300),
                   "source": _text(t.get("source"), 300), "for": t["for"] if _count(t.get("for")) else 0}
            if t["state"] == "asked":
                row["asked"] = _text(t.get("asked"), 4000)
            rows.append(row)
        out.append({"project": p["project"], "run": _text(p.get("run"), 64), "done": p["done"] if _count(p.get("done")) else 0,
                    "more": p["more"] if _count(p.get("more")) else 0, "tasks": rows})
    return out


def tasks(run):
    """{"ok": true, "kit": whether the kit is there, "lists": whether that kit lists its tasks (an older one does
    not), "projects": [{"project", "run": the agent its open tasks are given to or "", "done": how many are done,
    "more": how many of its tasks the kit's list had no room for, "tasks": [{"id", "state", "agent", "goal",
    "source", "for": seconds in this state, "asked": what a task that asked asks}]}], "more": how many projects
    the list had no room for}. A kit that failed is an error with its last words, not an older kit"""
    none = {"ok": True, "kit": True, "lists": False, "projects": [], "more": 0}
    got = run(TASKS, TASKS_TAIL)
    if not got["ok"]:
        return got
    if not isinstance(got.get("return"), int):
        return {"ok": False, "error": NO_END % "kit task list"}
    if got.get("return") == NO_KIT:
        return dict(none, kit=False)
    lines = got.get("output", "").strip().splitlines()
    if got.get("return") != 0:
        if any(x.strip() in OLDER for x in lines):      # a kit older than the list says how it is used
            return none
        return {"ok": False, "error": _last(got.get("output")) or "kit task list: exit code %s" % got.get("return")}
    try:   # the list is one line; what the kit warns of on the way may come after it
        doc = json.loads(next(x for x in reversed(lines) if x.startswith("{")))
    except (ValueError, StopIteration):
        return {"ok": False, "error": "the kit's list of tasks is not read: it is not a list, or too long"}
    more = doc.get("more") if isinstance(doc, dict) else 0
    return dict(none, lists=True, projects=_projects(doc), more=more if _count(more) else 0)


def _words(text, what):
    """a free text as base64 for a script, or the refusal"""
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8", "replace")) > TEXT_MAX:
        return None, refused("%s: a text of up to %d bytes" % (what, TEXT_MAX))
    return base64.b64encode(text.encode("utf-8", "replace")).decode("ascii"), None


def _a_project(project):
    return isinstance(project, str) and PROJECT_RE.fullmatch(project) and ".." not in project


def add(run, project, goal):
    """a new task of the project, open: "output" is its ID"""
    if not _a_project(project):
        return refused("the project: a name of letters, digits, dot, dash and underscore")
    words, no = _words(goal, "the goal")
    return no or _ran(run(TASK_ADD % (words, project)), "kit task add")


def answer(run, project, tid, text):
    """the owner's answer to a task that asked: the task goes on in the conversation that asked"""
    if not _a_project(project):
        return refused("the project: a name of letters, digits, dot, dash and underscore")
    if not _count(tid) or not tid:
        return refused("the task: its number")
    words, no = _words(text, "the answer")
    return no or _ran(run(TASK_ANSWER % (words, project, tid)), "kit task answer")


def _a_task(project, tid):
    """the refusal of a project and a task's number that are not ones, or None"""
    if not _a_project(project):
        return refused("the project: a name of letters, digits, dot, dash and underscore")
    if not _count(tid) or not tid:
        return refused("the task: its number")
    return None


def show(run, project, tid):
    """the task's file as the kit keeps it: "output" is its text, its end when "cut" says the start was left out"""
    got = _a_task(project, tid) or _ran(run(TASK_SHOW % (project, tid), SHOW_TAIL), "kit task show")
    return dict(got, cut=len(got.get("output", "")) >= SHOW_TAIL) if got["ok"] else got


def give(run, project, tid, agent):
    """one open or failed task given to the agent: a new session of the project, the task its first message"""
    if not isinstance(agent, str) or not AGENT_RE.fullmatch(agent):
        return refused("the agent: a name of small letters, digits and dashes")
    return _a_task(project, tid) or _ran(run(TASK_GIVE % (project, tid, agent)), "kit task give")


def drop(run, project, tid):
    """the task's state set to dropped; its file is kept on the machine, and the kit has no way back"""
    return _a_task(project, tid) or _ran(run(TASK_DROP % (project, tid)), "kit task drop")


def _word(text, what, most):
    """a free text of one line as one word of a script, as base64, or the refusal"""
    if not isinstance(text, str) or not text.strip() or len(text) > most or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None, refused("%s: one line of up to %d characters" % (what, most))
    return WORD % base64.b64encode(text.strip().encode("utf-8", "replace")).decode("ascii"), None


def issues(run, project, repo, label):
    """the open issues of a repository on GitHub taken as open tasks of the project, by the machine's own gh. repo
    "": the repository the machine's config names for the project. label "": every open issue, which the kit
    refuses of a public repository (anyone opens an issue there, and a task's words go to an agent)"""
    if not _a_project(project):
        return refused("the project: a name of letters, digits, dot, dash and underscore")
    if not isinstance(repo, str) or (repo and not REPO_RE.fullmatch(repo)):
        return refused("the repository: OWNER/NAME, or nothing for the project's own")
    if isinstance(label, str) and ("," in label or '"' in label):
        return refused("the label: one label, with no comma and no double quote (gh reads those as a list)")
    word, no = ("", None) if label == "" else _word(label, "the label", LABEL_MAX)
    return no or _ran(run(TASK_ISSUES % (project, " " + repo if repo else "", " --label" + word if word else "")),
                      "kit task import")


def boxes(run, project, name):
    """the unticked boxes of a Markdown file on the machine taken as open tasks of the project; a path that is not
    whole is read from the home folder there"""
    if not _a_project(project):
        return refused("the project: a name of letters, digits, dot, dash and underscore")
    if isinstance(name, str) and name.strip().startswith("-"):
        return refused("the file: its path on the machine, not an option of the kit")
    word, no = _word(name, "the file", FILE_MAX)
    return no or _ran(run(TASK_BOXES % (project, word)), "kit task import")


def work(run, project, agent):
    """the project's open tasks given one after another to the agent, a new session each; agent "": no next task
    is given, the one given now goes to its end"""
    if not _a_project(project):
        return refused("the project: a name of letters, digits, dot, dash and underscore")
    if not isinstance(agent, str) or (agent and not AGENT_RE.fullmatch(agent)):
        return refused("the agent: a name of small letters, digits and dashes")
    return _ran(run(TASK_RUN % (project, agent or "--off")), "kit task run")


def autostarts(run):
    """{"ok": true, "kit": whether the kit is there, "lists": whether that kit says its autostart (an older one does
    not), "projects": [{"project", "autostart": false, true (the project's own agent) or [AGENTS]}], "agents": the
    agents the kit there knows}: which projects start when the machine starts"""
    none = {"ok": True, "kit": True, "lists": False, "projects": [], "agents": []}
    got = run(AUTOSTARTS)
    if not got["ok"]:
        return got
    if not isinstance(got.get("return"), int):
        return {"ok": False, "error": NO_END % "kit autostart list"}
    if got.get("return") == NO_KIT:
        return dict(none, kit=False)
    lines = got.get("output", "").strip().splitlines()
    if got.get("return") != 0:
        if any(x.strip().startswith(AUTOSTART_OLDER) for x in lines):
            return none
        return {"ok": False, "error": _last(got.get("output")) or "kit autostart list: exit code %s" % got.get("return")}
    try:
        doc = json.loads(next(x for x in reversed(lines) if x.startswith("{")))
    except (ValueError, StopIteration):
        return {"ok": False, "error": "the kit's list of the autostart is not read"}
    doc = doc if isinstance(doc, dict) else {}
    projects = []
    for p in doc.get("projects") if isinstance(doc.get("projects"), list) else []:
        v = p.get("autostart") if isinstance(p, dict) else None
        if not isinstance(p, dict) or not isinstance(p.get("project"), str) or not _a_project(p["project"]):
            continue
        if isinstance(v, bool) or (isinstance(v, list) and v and all(isinstance(a, str) and AGENT_RE.fullmatch(a) for a in v)):
            projects.append({"project": p["project"], "autostart": v})
    agents = [a for a in doc.get("agents") if isinstance(a, str) and AGENT_RE.fullmatch(a)] \
        if isinstance(doc.get("agents"), list) else []
    return dict(none, lists=True, projects=projects, agents=agents)


def autostart_set(run, project, value):
    """the project's autostart set in the config there: value false (off), true (its own agent) or [AGENTS], a
    session each"""
    if not _a_project(project):
        return refused("the project: a name of letters, digits, dot, dash and underscore")
    if value is False:
        return _ran(run(AUTOSTART_SET % ("off", project, "")), "kit autostart off")
    if value is True:
        return _ran(run(AUTOSTART_SET % ("on", project, "")), "kit autostart on")
    if not isinstance(value, list) or not value or len(value) > 16 or len(set(map(str, value))) != len(value) \
            or not all(isinstance(a, str) and AGENT_RE.fullmatch(a) for a in value):
        return refused("the autostart: off, on, or a list of agents, each once")
    return _ran(run(AUTOSTART_SET % ("on", project, "".join(" " + a for a in value))), "kit autostart on")


def autostart_run(run):
    """kit autostart there now: a session of each project marked that has none running"""
    return _ran(run(AUTOSTART_RUN), "kit autostart")
