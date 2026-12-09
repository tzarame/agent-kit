"""tasks.py - the task store: one Markdown file a task, ~/.local/share/agent-kit/tasks/PROJECT/ID.md, a header of
`key: value` lines between `---` and a body (control-panel, decision 3). The file is the kit's record of a task:
what is asked may be kept elsewhere, in a spec's task list, an issue on GitHub, a file, anywhere; the task then names
that place in `source` (decision 19), and the agent reads it there and marks it done there. kit task add|list|show|drop. A dropped task
keeps its file, with the state dropped; a run of its project goes on with the next one. kit task give starts a new session of Claude Code with the task as its first
message; the session's Stop hook runs kit task stop, which writes the answer into the task (decision 4).

Nobody watches a session started for a task (decision 20). Its answer ends with a line that says how it ended: done,
asked (the owner's answer is needed), failed; an answer with none is sent back by the hook, which tells the session
to go on, a few times. kit task answer writes the owner's answer into the task and the task goes on in the
conversation that asked. kit task run works the project's open tasks from the first to the last, one session each:
the hook of a session whose task ended gives the next one. kit task import makes a task of each unticked box of a
Markdown file, or of each open issue of a repository on GitHub (decision 21). Standard library only."""
import collections, datetime, fcntl, json, os, re, time

from kit import config, plan
from kit.sessions import start, tmux

# session: the kit's session that has, or had, the task; conversation: Claude Code's ID of what was said there, to
# go on with it after an answer; nudged: how many times the session was told to go on; since: when the task came
# into its state
FIELDS = ("id", "project", "state", "agent", "engine", "branch", "parent", "source", "session", "conversation",
          "nudged", "since")
SHOWN_DONE, GOAL_MAX, ASKED_MAX = 20, 200, 4000   # of kit task list --json: done tasks listed, characters of a text
LIST_MAX = 300000                                 # characters of that list as a whole: who reads it reads so much
SHOWN_FIRST = ("asked", "given", "failed", "broken", "open", "done")   # what a list too long keeps, in this order
SOURCE_MAX = 300
NAME_MAX = 64                                 # characters of an agent's name in the list for the panel
STATES = ("open", "given", "asked", "done", "failed", "dropped")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
AGENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
BOX = re.compile(r"^\s*[-*+] \[ \] +(\S.*)$")   # an unticked box of a Markdown list
ISSUES_MAX = 500                              # open issues read of a repository: the newest, as gh lists them
LABEL_MAX = 50                                # characters of a label on GitHub
NUDGES = 5                                    # times a session is told to go on, each giving of a task
USAGE = """\
usage: kit task COMMAND
  kit task add PROJECT "GOAL" [--parent ID] [--from SOURCE]
                                              a new task of the project, open; prints its ID. GOAL -: the goal is
                                              read from the input. SOURCE: where the
                                              task is kept, one line: a spec's task (openspec/changes/NAME/tasks.md 4.2),
                                              an issue (owner/name#12 or its address), a file, any other place
  kit task list PROJECT [--all]               the project's tasks: ID, state, agent, goal; --all with the dropped
  kit task list --json                        the tasks of every project, for the panel: one line of JSON
  kit task show PROJECT ID                    the task's file
  kit task drop PROJECT ID                    the task's state set to dropped; its file is kept; a run goes on
  kit task give PROJECT ID AGENT              a new session of the project as the agent, the task its first message;
                                              the task is given, and done when the session's answer ends it
  kit task import PROJECT FILE                a task of each unticked box (- [ ] TEXT) of the Markdown file, which
                                              it names as its source; a box that is a task already is left
  kit task import PROJECT --issues [OWNER/NAME] [--label LABEL]
                                              a task of each open issue of the repository on GitHub (the one the
                                              config names for the project, when none is named), read by gh; an
                                              issue that is a task already is left. --label: only the issues of
                                              that label; a public repository is read only with a label, since
                                              anyone can open an issue there
  kit task run PROJECT AGENT                  the project's open tasks from the first to the last, one session of
                                              the agent each: the next is given when the one before ended (done,
                                              failed, or asked), and the ended session is closed
  kit task run PROJECT --off                  no next task is given; the one given now goes to its end
  kit task answer PROJECT ID "TEXT"           the owner's answer to a task that asked: the task goes on in the
                                              conversation that asked, at once, or in its turn in a run. TEXT -:
                                              the answer is read from the input
"""
RESULT = "\n## Result\n"                       # the body's last section, the kit's: the last such line begins it
RESULT_LINE = re.compile(r"^## Result[ \t]*$", re.M)
MESSAGE_MAX = 100000                          # bytes of a first message: one word of a command line holds 128 KiB
END = "=== TASK %s DONE ==="                   # the line that ends a task, alone in the agent's answer
ASKS = "=== TASK %s ASKS ==="
FAILED = "=== TASK %s FAILED ==="
ENDS = (("done", END), ("asked", ASKS), ("failed", FAILED))
SECTION_LINE = re.compile(r"^## (Result|Asked|Answered)[ \t]*$")   # the kit's own headings in a task's body
ANSWERED = "\n## Answered\n"
LINES = """\
End your answer with one of these lines, alone on its line:
%(done)s    the task is done and checked
%(asks)s    you need the owner's answer: above the line, each question with its options and the one you would
take; his answer comes as your next message
%(failed)s  it cannot be done: above the line, why, and what you tried
An answer with none of these lines is not read: the kit tells you to go on, unless a subagent or a command you
started still runs in the background; then its notice wakes you."""
RULES = """\
Nobody watches this session: a question in it is read by no one, and a wait in it never ends. Go to the task's end
without a stop. What the rules let you decide, decide: take the plainest option that can be undone, name it in your
answer as an assumption, and go on. Ask only what the rules make you ask first, or what only the owner knows and a
wrong guess could not be undone; before you ask, do every step that does not need the answer. When you ask and have
the tool PushNotification, tell the owner with it first, in one line: the project, the task's number, what you ask.
"""
MESSAGE = """\
This is task %(id)s of the project %(project)s. Do it, and check the result.
%(source)s%(body)s
%(rules)s%(lines)s"""
GOES_ON = """\
The owner's answer to what task %(id)s asked:

%(answer)s

Go on with the task, to its end.
%(rules)s%(lines)s"""
NUDGE = """\
Task %(id)s is not ended, and nobody reads this answer. Go on with it now, to its end; do not ask whether to go on.
%(lines)s"""
CLOSED = "\n\n(the kit: the session stopped %d times with no end line; the task is closed as failed)"


FROM = """\
The task is kept in: %s
Read it there first: that place says what is asked, the text below is only its short form. When the task is done and
checked, mark it done there too, the way that place marks it (the box of a task list ticked, a comment on an issue
with what was done), and close nothing the owner has not asked to close.
"""


class TaskError(Exception):
    pass


class Busy(TaskError):
    """the task is being given, or was given, by another run of the kit"""


def folder(io, project):
    if not NAME.fullmatch(project or ""):       # fullmatch: $ alone would let a last newline through
        raise TaskError("not a project's name: %r" % project)
    return os.path.join(io.tasks, project)


def path(io, project, tid):
    if not re.fullmatch(r"[0-9]+", tid or ""):
        raise TaskError("not a task's ID: %r" % tid)
    return os.path.join(folder(io, project), "%d.md" % int(tid))


def parse(text):
    """(header, body) of a task's file; TaskError when it is not one"""
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        raise TaskError("no header between --- lines")
    head = {}
    for line in m.group(1).split("\n"):
        key, sep, value = line.partition(":")
        if not sep or key.strip() not in FIELDS:
            raise TaskError("not a field of a task: %r" % line)
        head[key.strip()] = value.strip()
    if head.get("state") not in STATES:
        raise TaskError("not a state of a task: %r" % head.get("state"))
    return head, m.group(2)


def text(head, body):
    return "---\n" + "".join("%s: %s\n" % (k, head.get(k, "")) for k in FIELDS) + "---\n" + body


def read(io, project, tid):
    t = io.read(path(io, project, tid))
    if t is None:
        raise TaskError("no task %s in %s" % (tid, project))
    return parse(t)


def ids(io, project):
    try:
        names = os.listdir(folder(io, project))
    except FileNotFoundError:
        return []
    return sorted(int(n[:-3]) for n in names if re.fullmatch(r"[0-9]+\.md", n))


def goal(body):
    """the first line of the body's goal, for a list"""
    for line in body.split("\n"):
        if line.strip() and not line.startswith("#"):
            return line.strip()
    return ""


def add(io, project, goal_text, parent="", source=""):
    source = source.strip()
    if "\n" in source or "\r" in source or len(source) > SOURCE_MAX:
        raise TaskError("the source is one line of up to %d characters" % SOURCE_MAX)
    if not goal_text.strip():
        raise TaskError("the goal is empty")
    if parent:
        read(io, project, parent)
    tid = str((ids(io, project) or [0])[-1] + 1)
    head = {"id": tid, "project": project, "state": "open", "parent": parent, "source": source, "since": io.now()}
    body = "\n## Goal\n\n%s\n\n## Inputs\n\n## Check\n\n## Result\n" % goal_text.strip()
    p = path(io, project, tid)
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    # O_EXCL: two adds at once never write one file
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text(head, body))
    io.log({"event": "task", "do": "add", "project": project, "id": tid})
    return tid


def set_state(io, project, tid, state):
    head, body = read(io, project, tid)
    old, head["state"], head["since"] = head["state"], state, io.now()
    io.put(path(io, project, tid), text(head, body))
    io.log({"event": "task", "do": "state", "project": project, "id": tid, "from": old, "to": state})
    return old


def result_part(body):
    """the body's result: all after the last line `## Result`"""
    found = list(RESULT_LINE.finditer(body))
    return body[found[-1].end():].strip() if found else ""


def lasts(io, head, p):
    """seconds the task is in its state: since the time its header names, else since its file was written"""
    try:
        then = datetime.datetime.fromisoformat(head.get("since") or "").timestamp()
        now = datetime.datetime.fromisoformat(io.now()).timestamp()   # the clock that wrote `since`
    except ValueError:
        then, now = os.path.getmtime(p), time.time()                  # a file's time is the machine's clock
    return max(0, int(now - then))


def cut(text, most):
    """the text, or its start and a mark that it goes on, of most characters"""
    return text if len(text) <= most else text[:most - 1].rstrip() + "\u2026"


def listed(io):
    """kit task list --json: the tasks of every project of the machine, for the panel, as one line:
    {"projects": [{"project", "run": the agent its open tasks are given to or "", "done": how many are done, "more":
    how many of its tasks the list has no room for, "tasks": [{"id", "state", "agent", "goal": the start of its first
    line, "source", "for": seconds in this state, and of a task that asked "asked": the end of what it asked}]}],
    "more": how many projects the list has no room for}. The dropped are left out, and of the done all but the last
    SHOWN_DONE; a task whose file is not read has the state broken and the reason as its goal. The line has at most
    LIST_MAX characters: when the tasks are more, the ones that asked are kept first, over all projects, then the
    given, the failed, the open (the first ones: they are given next), the done (the last ones) (SHOWN_FIRST), and
    the rest is counted"""
    found = []
    try:
        names = sorted(n for n in os.listdir(io.tasks) if NAME.fullmatch(n) and os.path.isdir(os.path.join(io.tasks, n)))
    except OSError:
        names = []
    for project in names:
        rows = []
        for n in ids(io, project):
            try:
                head, body = read(io, project, str(n))
                if head["state"] == "dropped":
                    continue
                row = {"id": n, "state": head["state"], "agent": (head.get("agent") or "")[:NAME_MAX],
                       "goal": cut(goal(body), GOAL_MAX), "source": head.get("source") or "",
                       "for": lasts(io, head, path(io, project, str(n)))}
                if head["state"] == "asked":
                    end = ASKS % n
                    row["asked"] = "\n".join(x for x in result_part(body).split("\n")
                                             if x.strip() != end).strip()[-ASKED_MAX:]
            except (TaskError, OSError, ValueError) as e:
                row = {"id": n, "state": "broken", "agent": "", "goal": cut(str(e), GOAL_MAX), "source": "", "for": 0}
            rows.append(row)
        done = [r["id"] for r in rows if r["state"] == "done"]
        rows = [r for r in rows if r["id"] not in done[:-SHOWN_DONE]]
        if rows or done:
            found.append({"project": project, "run": (run_agent(io, project) or "")[:NAME_MAX], "done": len(done),
                          "more": 0, "tasks": rows})
    # what the room lets, in this order: the tasks that asked, each with its project's own line; the lines of the
    # other projects, so each is named with its counts; then the other tasks by their state, of the done the newest
    room, named, kept = [LIST_MAX - 40], set(), set()
    line = {p["project"]: len(json.dumps(dict(p, more=10 ** 9, tasks=[]))) + 2 for p in found}

    def keep(state):
        for p in found:
            for r in (reversed(p["tasks"]) if state == "done" else p["tasks"]):
                size = len(json.dumps(r)) + 2 + (0 if p["project"] in named else line[p["project"]])
                if r["state"] == state and size <= room[0]:
                    room[0] -= size
                    named.add(p["project"])
                    kept.add((p["project"], r["id"]))
    keep(SHOWN_FIRST[0])
    for p in found:
        if p["project"] not in named and line[p["project"]] <= room[0]:
            room[0] -= line[p["project"]]
            named.add(p["project"])
    for state in SHOWN_FIRST[1:]:
        keep(state)
    out = [p for p in found if p["project"] in named]
    for p in out:
        rows = [r for r in p["tasks"] if (p["project"], r["id"]) in kept]
        p["more"], p["tasks"] = len(p["tasks"]) - len(rows), rows
    io.out.write(json.dumps({"projects": out, "more": len(found) - len(out)}) + "\n")
    return 0


def goal_part(body):
    """the body before its result: all before the last line `## Result`, or all of it when it has none"""
    found = list(RESULT_LINE.finditer(body))
    return body[:found[-1].start()] if found else body


def lines(tid):
    return LINES % {"done": END % tid, "asks": ASKS % tid, "failed": FAILED % tid}


def down(said):
    """the text with each line that is one of the kit's headings one level down, so the kit's own stay the last"""
    return "\n".join("#" + line if SECTION_LINE.fullmatch(line) else line for line in said.strip().split("\n"))


def marked(p):
    """the mark of a give of the task: the file p.giving, held by a lock that ends with this run of the kit, so the
    file a killed give left holds nothing. -> the open file, to be given to unmarked; Busy when a give holds it"""
    for _ in range(3):
        fd = os.open(p + ".giving", os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if os.fstat(fd).st_ino == os.stat(p + ".giving").st_ino:
                return fd
        except FileNotFoundError:           # the file was that of a give that ended at this moment: once more
            pass
        except OSError:
            os.close(fd)
            break
        os.close(fd)
    raise Busy("task %s is being given now" % os.path.basename(p)[:-3])


def unmarked(io, p, fd):
    try:
        io.remove(p + ".giving")            # removed while held: who had it open finds another file there
    finally:
        os.close(fd)


def give(io, project, tid, agent):
    """the task given to the agent: the state given first, so the session's first stop finds it, then a new session
    of the project as the agent, not opened; a start that fails leaves the task as it was. A task that asked and was
    answered goes on, with the answer, in the conversation that asked, when the agent is the same and the
    conversation is still there"""
    p = path(io, project, tid)
    read(io, project, tid)
    if not AGENT.fullmatch(agent or ""):
        raise TaskError("not an agent's name: %r" % agent)
    mark = marked(p)      # one give of a task at a time: two would both find it open and start two sessions
    try:
        head, body = read(io, project, tid)
        if head["state"] not in ("open", "failed"):
            raise (Busy if head["state"] == "given" else TaskError)(
                "task %s is %s; only an open or a failed task is given" % (tid, head["state"]))
        before = text(head, body)
        tid = head["id"] = str(int(tid))          # the ID as the file has it: 01 is the task 1, and so is its end line
        part = goal_part(body)
        message = MESSAGE % {"id": tid, "project": project, "body": part.rstrip() + "\n", "rules": RULES,
                             "lines": lines(tid), "source": FROM % head["source"] if head.get("source") else ""}
        if len(message.encode("utf-8")) > MESSAGE_MAX:
            raise TaskError("task %s is too long to be a first message (over %d bytes); put the long part in a "
                            "file and name it in the task" % (tid, MESSAGE_MAX))
        said, again = part.rfind(ANSWERED), ()
        if head["state"] == "open" and head.get("conversation") and head.get("agent") == agent and said >= 0:
            again = (head["conversation"], GOES_ON % {"id": tid, "answer": part[said + len(ANSWERED):].strip(),
                                                      "rules": RULES, "lines": lines(tid)})
        given = []

        def session(sid):
            """the task given to the session of this ID: written when the start's checks passed, before its session"""
            given.append(text(dict(head, state="given", agent=agent, engine="claude", session=sid, nudged="",
                                   conversation=again[0] if again else "", since=io.now()), body))
            io.put(p, given[0])

        rc = None
        try:
            rc = start.start(io, [project, "--agent", agent, "--new"], detached=True,
                             task=(message, "%s/%s" % (project, tid)) + again, made=session)
        finally:                           # a start that failed or broke: put back only what this give wrote
            if rc != 0 and given and io.read(p) == given[0]:
                io.put(p, before)
        if rc != 0:
            return rc
    finally:
        unmarked(io, p, mark)
    io.log({"event": "task", "do": "give", "project": project, "id": tid, "agent": agent})
    io.out.write("task %s given to %s\n" % (tid, agent))
    return 0


def drop(io, project, tid):
    """the task dropped, whatever its state, but not while it is being given: under the mark of a give, so the
    session a give starts at this moment is not left with a task that is no longer its, and the session read is the
    one the file names when it is written. -> (the state before, the session the task was last given to)"""
    p = path(io, project, tid)
    read(io, project, tid)                 # a task that is not there is said before a mark is made beside it
    mark = marked(p)
    try:
        sid = read(io, project, tid)[0].get("session") or ""
        return set_state(io, project, tid, "dropped"), sid
    finally:
        unmarked(io, p, mark)


def answer(doc):
    """the session's last answer, of a Stop hook's input: its last_assistant_message, else the text of the
    conversation file after the last message that is not the agent's"""
    if isinstance(doc.get("last_assistant_message"), str):
        return doc["last_assistant_message"]
    parts = []
    with open(doc["transcript_path"], encoding="utf-8") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict) or e.get("isSidechain") or e.get("type") not in ("user", "assistant"):
                continue
            if e["type"] == "user":
                parts = []
                continue
            content = (e.get("message") or {}).get("content")
            parts += [c["text"] for c in content if isinstance(c, dict) and c.get("type") == "text"
                      and isinstance(c.get("text"), str)] if isinstance(content, list) else []
    return "\n\n".join(parts)


def mark(said, tid):
    """what the answer's last end line of the task's says: done, asked, failed; None when it has none"""
    known = {line % tid: state for state, line in ENDS}
    found = [known[line.strip()] for line in said.split("\n") if line.strip() in known]
    return found[-1] if found else None


def stop(io):
    """kit task stop, run by the Stop hook of a session started for a task: the session's answer into the task's
    result, each time it stops with an answer. The answer's end line sets the state: done, asked, failed. An answer
    with no line of the task's is sent back: the hook's output tells Claude Code not to stop, and the session to go
    on, NUDGES times a giving; then the task is failed. It is not sent back while the session has a subagent or a
    command running in the background (Claude Code names them in the hook's input, background_tasks; seen on
    2.1.336): their notice wakes the session. A task that asked is left until an answer of the session ends
    it (the owner wrote there himself); a task not given and not asked is left. When the task ended and the project
    is worked in a run, the next step of the run is started apart. It never fails the turn: a mistake goes to the log"""
    ref = io.environ.get(plan.TASK_VAR) or ""
    project, _, tid = ref.partition("/")
    try:
        doc = json.loads(io.inp.read())
        said = answer(doc)
        head, body = read(io, project, tid)
        was, tid, sid = head["state"], str(int(tid)), io.environ.get(plan.SESSION_VAR) or ""
        if was not in ("given", "asked"):
            return 0
        if head.get("session") and sid != head["session"]:      # a session of an earlier giving: the task is not its
            io.log({"event": "task", "do": "result", "task": ref, "error": "not the task's session: %s" % sid})
            return 0
        says, note, nudge = mark(said, tid), "", False
        if says is None and was == "asked":
            return 0
        if says in ("done", "asked", "failed"):
            head["state"], head["nudged"] = says, ""
        elif not any(isinstance(t, dict) and t.get("status") == "running" for t in doc.get("background_tasks") or ()):
            told = int(head.get("nudged") or 0)
            if told >= NUDGES:
                head["state"], head["nudged"], note = "failed", "", CLOSED % (told + 1)
            else:
                head["nudged"], nudge = str(told + 1), True
        cid = doc.get("session_id")
        if head["state"] != was:
            head["since"] = io.now()
        head["session"] = sid if plan.ID.fullmatch(sid) else ""
        head["conversation"] = cid if isinstance(cid, str) and re.fullmatch(r"[A-Za-z0-9-]{1,64}", cid) else ""
        if said.strip():
            body = goal_part(body).rstrip("\n") + "\n" + RESULT + "\n" + down(said) + note + "\n"
        elif note:                         # a stop with no answer keeps the result there is
            body = body.rstrip("\n") + note + "\n"
        io.put(path(io, project, tid), text(head, body))
        io.log({"event": "task", "do": "result", "project": project, "id": tid, "state": head["state"]})
        if nudge:
            io.out.write(json.dumps({"decision": "block", "reason": NUDGE % {"id": tid, "lines": lines(tid)}}) + "\n")
        elif head["state"] != "given" and run_agent(io, project):
            io.spawn(["task", "next", project] + ([head["session"]] if head["session"] else []))
    except (TaskError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        io.log({"event": "task", "do": "result", "task": ref, "error": str(e) or type(e).__name__})
    return 0


def run_file(io, project):
    return os.path.join(folder(io, project), "run")


def run_agent(io, project):
    """the agent the project's open tasks are given to, one after another; None when the project has no run"""
    return (io.read(run_file(io, project)) or "").strip() or None


def advance(io, project):
    """the next step of the project's run, safe to take twice: nothing while a task is given; else the first open
    task is given to the run's agent; with none open the run is over, unless a task asked and waits for its answer.
    A task that cannot be given stops the run. -> what was done, in a word"""
    agent = run_agent(io, project)
    if not agent:
        return "off"
    states = [(n, read(io, project, str(n))[0]["state"]) for n in ids(io, project)]
    if any(s == "given" for _, s in states):
        return "busy"
    did, why = "over", ""
    for n, s in states:
        if s == "open":
            try:
                did = "given" if give(io, project, str(n), agent) == 0 else "stopped"
            except Busy:                   # another step of the run gives it at this moment
                return "busy"
            except (TaskError, OSError) as e:
                did, why = "stopped", str(e)
                io.err.write("kit task: %s\n" % e)
            if did == "stopped":
                io.err.write("kit task: the run of %s is stopped: task %d was not given\n" % (project, n))
            break
    else:
        if any(s == "asked" for _, s in states):
            return "waits"
    if did != "given":
        io.remove(run_file(io, project))
    io.log(dict({"event": "task", "do": "run", "project": project, "run": did}, **({"error": why} if why else {})))
    return did


def close(io, project, sid):
    """the kit's session closed, when it was started for a task of the project, is the session that task was last
    given to, and the task is not given now"""
    if not plan.ID.fullmatch(sid or "") or sid not in dict(tmux.sessions(io)):
        return False
    try:
        ref = config.read_json(io.session_file(sid))["env"][plan.TASK_VAR]
        head = read(io, project, ref.partition("/")[2])[0] if ref.startswith(project + "/") else {}
        if head.get("session") != sid or head["state"] == "given":
            return False
    except (config.ConfigError, TaskError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    return tmux.kill(io, [sid]) == 0


def run(io, project, agent):
    """kit task run: the project's open tasks from the first to the last, one session of the agent each"""
    if agent == "--off":
        io.out.write("no next task of %s is given\n" % project if io.remove(run_file(io, project))
                     else "the tasks of %s were not in a run\n" % project)
        return 0
    if not AGENT.fullmatch(agent):
        raise TaskError("not an agent's name: %r" % agent)
    left = [n for n in ids(io, project) if read(io, project, str(n))[0]["state"] == "open"]
    if not left:
        raise TaskError("no open task in %s; add one: kit task add %s \"GOAL\"" % (project, project))
    io.put(run_file(io, project), agent + "\n")
    did = advance(io, project)
    if did == "stopped":
        return 1
    io.out.write("%d open task%s of %s: one after another, to %s%s\n" % (
        len(left), "" if len(left) == 1 else "s", project, agent,
        "; the first when the task given now ends" if did == "busy" else ""))
    return 0


def answered(io, project, tid, words):
    """kit task answer: the owner's answer written into the task under what it asked; the session that asked is
    closed when it is still there, and the task goes on in its conversation: at once, or in its turn in a run"""
    if not words.strip():
        raise TaskError("the answer is empty")
    head, body = read(io, project, tid)
    if head["state"] != "asked":
        raise TaskError("task %s is %s; only a task that asked is answered" % (tid, head["state"]))
    body = "%s\n\n## Asked\n\n%s\n%s\n%s\n%s" % (goal_part(body).rstrip("\n"), result_part(body), ANSWERED,
                                                   down(words), RESULT)
    head["state"], head["since"], tid = "open", io.now(), str(int(tid))
    io.put(path(io, project, tid), text(head, body))
    io.log({"event": "task", "do": "answer", "project": project, "id": tid})
    close(io, project, head.get("session"))
    if run_agent(io, project):
        did = advance(io, project)
        if did == "stopped":               # advance said why
            io.out.write("task %s answered; it is open: the run of %s is stopped\n" % (tid, project))
            return 1
        io.out.write("task %s answered; it goes on %s\n" % (
            tid, "now" if read(io, project, tid)[0]["state"] == "given" else "in its turn of the run"))
        return 0
    return give(io, project, tid, head["agent"])


def take(io, project, name):
    """kit task import: a task of each unticked box of the Markdown file, with the file and the box as its source
    (the box's whole text is the goal; the source holds its beginning); a box that is a task of the project already
    (not a dropped one) is left, so it is safe to run again. Boxes of one source are told apart by their number:
    the second such box is the second such task"""
    p = os.path.abspath(io.expand(name))
    if len(p) > SOURCE_MAX - 40 or "\n" in p or "\r" in p:
        raise TaskError("the file's path is too long to be named in a task, or has a line break: %r" % p[:80])
    doc = io.read(p)
    if doc is None:
        raise TaskError("no file %s" % p)
    have = collections.Counter()
    for n in ids(io, project):
        head, _ = read(io, project, str(n))
        if head["state"] != "dropped":
            have[head.get("source")] += 1
    new, there = [], 0
    for line in doc.split("\n"):
        m = BOX.match(line.rstrip("\r"))
        if not m:
            continue
        source = ("%s: %s" % (p, m.group(1).strip()))[:SOURCE_MAX].strip()      # as add keeps it
        if have[source] > 0:
            have[source] -= 1
            there += 1
            continue
        new.append(add(io, project, m.group(1).strip(), source=source))
    return taken(io, new, there)


def taken(io, new, there):
    """what an import says: the tasks it added, and how many were tasks already"""
    io.out.write("%d task%s added%s%s\n" % (len(new), "" if len(new) == 1 else "s",
                                           " (%s to %s)" % (new[0], new[-1]) if len(new) > 1 else
                                           " (%s)" % new[0] if new else "",
                                           "; %d %s already" % (there, "was a task" if there == 1 else "were tasks")
                                           if there else ""))
    return 0


def issue_words(words):
    """[OWNER/NAME] [--label LABEL] of an import of issues -> (the repository or "", the label or ""); None when the
    words are not these"""
    words, label = list(words), ""
    if "--label" in words:
        at = words.index("--label")
        if at + 1 >= len(words) or not words[at + 1].strip():
            return None
        label = words[at + 1]
        del words[at:at + 2]
    return (words[0] if words else "", label) if len(words) <= 1 else None


def issues(io, project, repo="", label=""):
    """kit task import PROJECT --issues [OWNER/NAME] [--label LABEL]: a task of each open issue of the repository on
    GitHub, the oldest first, read by gh as the machine is signed in. The goal is the issue's number and title, the
    source OWNER/NAME#N: the agent reads the issue itself. With no repository named, the one the config names for the
    project. With a label, only the issues that have it. An issue's words are a stranger's when anyone can open one:
    a public repository is read only with a label, which only those with rights on the repository set. An issue
    that is a task of the project already (not a dropped one) is left: safe to run again"""
    path(io, project, "1")                                   # the project's name is one
    if any(ord(c) < 32 or ord(c) == 127 for c in label) or len(label.strip()) > LABEL_MAX:   # before the strip:
        raise TaskError("a label is one line of at most %d characters" % LABEL_MAX)          # it takes "\x1f" too
    label = label.strip()
    if "," in label or '"' in label:
        # gh reads the word of --label as a list: "," and '""' ask for no label at all, and every issue comes back
        raise TaskError("a label with a comma or a double quote cannot be named: gh reads it as a list of labels")
    try:
        repo = repo or start.repository(io, project) or ""
    except config.ConfigError as e:
        raise TaskError(str(e))
    if not repo:
        raise TaskError("the config names no repository for %s: name it, kit task import %s --issues OWNER/NAME"
                        % (project, project))
    if not config.REPO.fullmatch(repo):
        raise TaskError("a repository is named OWNER/NAME, not %r" % repo[:80])
    # gh's words of an error, all of them in one line: its last line alone does not say that it is not signed in
    env, last = start.github_env(io), lambda err, rc: " ".join(err.split())[:300] or "exit code %d" % rc
    if not label:
        rc, out, err = io.visibility(repo, env)
        if rc != 0:
            raise TaskError("gh repo view of %s: %s" % (repo, last(err, rc)))
        try:
            seen = json.loads(out)["visibility"]
        except (ValueError, KeyError, TypeError):
            seen = None
        if seen == "PUBLIC":
            raise TaskError("%s is public: anyone can open an issue there, and a task's words are given to an agent. "
                            "Take the issues of a label, which only those with rights there set: "
                            "kit task import %s --issues %s --label LABEL" % (repo, project, repo))
        if seen not in ("PRIVATE", "INTERNAL"):
            raise TaskError("gh did not say whether %s is public: nothing is taken from it" % repo)
    rc, out, err = io.issues(repo, env, ISSUES_MAX + 1, label)   # one more than is taken: whether there are more
    if rc != 0:
        raise TaskError("gh issue list of %s: %s" % (repo, last(err, rc)))
    try:
        doc = json.loads(out)
        found = sorted((int(i["number"]), " ".join(str(i["title"] or "").split())) for i in doc + [])   # a list only
        # what gh was asked is not taken for what it gave: with a label, an issue without it is a stranger's
        bare = sorted(int(i["number"]) for i in doc
                      if label and label.casefold() not in [(x["name"] + "").casefold() for x in i["labels"]])   # a text only
    except (ValueError, KeyError, TypeError):
        raise TaskError("gh issue list of %s gave no list of issues" % repo)
    if bare:
        raise TaskError("gh gave issues of %s that do not have the label %s (%s%s): nothing is taken"
                        % (repo, label, ", ".join("#%d" % n for n in bare[:5]), ", ..." if len(bare) > 5 else ""))
    have = set()
    for n in ids(io, project):
        head, _ = read(io, project, str(n))
        if head["state"] != "dropped":
            have.add(head.get("source"))
    new, there = [], 0
    for number, title in found[-ISSUES_MAX:]:                # the newest, the oldest of them first
        source = "%s#%d" % (repo, number)
        if source in have:
            there += 1
            continue
        have.add(source)
        new.append(add(io, project, "Issue %d: %s" % (number, title or "(no title)"), source=source))
    if len(found) > ISSUES_MAX:
        io.err.write("kit task: %s has more open issues: the newest %d were read\n" % (repo, ISSUES_MAX))
    return taken(io, new, there)


def task(io, args):
    """kit task add|list|show|drop|give|import|run|answer, and stop and next for the Stop hook"""
    cmd, rest = (args[0], list(args[1:])) if args else ("", [])
    try:
        if cmd == "add" and len(rest) in (2, 4, 6) and all(k in ("--parent", "--from") for k in rest[2::2]) \
                and len(set(rest[2::2])) == len(rest[2::2]):
            opts = dict(zip(rest[2::2], rest[3::2]))
            io.out.write(add(io, rest[0], io.inp.read() if rest[1] == "-" else rest[1], opts.get("--parent", ""),
                             opts.get("--from", "")) + "\n")
            return 0
        if cmd == "list" and rest == ["--json"]:
            return listed(io)
        if cmd == "list" and len(rest) in (1, 2) and rest[1:] in ([], ["--all"]):
            shown = 0
            for n in ids(io, rest[0]):
                head, body = read(io, rest[0], str(n))
                if head["state"] == "dropped" and "--all" not in rest:
                    continue
                if not shown:
                    io.out.write("%-5s %-8s %-10s %s\n" % ("ID", "STATE", "AGENT", "GOAL"))
                io.out.write("%-5s %-8s %-10s %s\n" % (n, head["state"], head.get("agent") or "-", goal(body)))
                shown += 1
            if not shown:
                io.out.write("no task in %s; add one: kit task add %s \"GOAL\"\n" % (rest[0], rest[0]))
            return 0
        if cmd == "show" and len(rest) == 2:
            io.out.write(text(*read(io, rest[0], rest[1])))
            return 0
        if cmd == "drop" and len(rest) == 2:
            old, sid = drop(io, rest[0], rest[1])
            io.out.write("task %s: %s -> dropped\n" % (rest[1], old))
            if run_agent(io, rest[0]):     # a run does not wait for a dropped task: its next step, apart, as the hook starts it
                io.spawn(["task", "next", rest[0]] + ([sid] if plan.ID.fullmatch(sid) else []))
            return 0
        if cmd == "give" and len(rest) == 3:
            return give(io, *rest)
        if cmd == "stop" and not rest:
            return stop(io)
        if cmd == "import" and len(rest) >= 2 and rest[1] == "--issues" and issue_words(rest[2:]) is not None:
            return issues(io, rest[0], *issue_words(rest[2:]))
        if cmd == "import" and len(rest) == 2:
            return take(io, *rest)
        if cmd == "run" and len(rest) == 2:
            return run(io, *rest)
        if cmd == "answer" and len(rest) == 3:
            return answered(io, rest[0], rest[1], io.inp.read() if rest[2] == "-" else rest[2])
        if cmd == "next" and len(rest) in (1, 2):      # the Stop hook's, apart from the session: its words go nowhere
            advance(io, rest[0])
            close(io, rest[0], rest[1] if len(rest) == 2 else "")
            return 0
    except (TaskError, OSError) as e:
        io.err.write("kit task: %s\n" % e)
        return 1
    io.err.write(USAGE)
    return 2
