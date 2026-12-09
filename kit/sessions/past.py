"""past.py - the kit's sessions that ended (kit kill, Claude Code exited, the machine restarted), kept so one can be
brought back with its own conversation by kit restart ID (the change past-sessions): ~/.config/agent-kit/past/ID.json
each, written whole, mode 600, with the ID, the project, the folder, the agent, the keys of the start, the
conversation, when it ended and the first words said in it; nothing of the session's environment. The newest KEEP are
kept, one for a conversation, each while Claude Code keeps its conversation. The conversation a running session is in
is the one the hook of agent-kit last wrote, sessions/ID.conversation (scripts/session-conversation.sh)."""
import datetime, errno, json, os, stat

from kit import config, plan
from kit.io import CONVERSATION, why

KEEP = 20            # records kept, the newest
WORDS = 60           # characters of the first words
LINES = 2000         # lines of a conversation read for its first words
FIELDS = ("id", "project", "agent", "ended", "words")    # of a record, as kit list --json gives it


def current(io, sid):
    """the conversation the running session ID is in, by the hook's file; None when it says none"""
    try:
        text = io.read(io.conversation_file(sid))
    except (OSError, UnicodeDecodeError):
        return None
    cid = (text or "").strip()
    return cid if CONVERSATION.fullmatch(cid) else None


def transcript(io, folder, cid):
    """the conversation's file: Claude Code's CID.jsonl among the folder's conversations, where --resume finds it"""
    return os.path.join(io.chats(folder), cid + ".jsonl")


def config_of(io, sid):
    """the config sessions/ID.json of a session of the kit, when it is one of this ID with its project, folder and
    keys; None else"""
    try:
        doc = config.read_json(io.session_file(sid))
    except config.ConfigError:
        return None
    keys = doc.get("keys") if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and doc.get("id") == sid and isinstance(doc.get("project"), str)
            and isinstance(doc.get("folder"), str) and isinstance(keys, list) and all(isinstance(k, str) for k in keys)):
        return None
    return doc


def agent_of(doc):
    """the agent a session runs as, by its config; None when none"""
    fields = doc.get("config") if isinstance(doc, dict) and isinstance(doc.get("config"), dict) else {}
    agent = fields.get("agent")
    return agent if isinstance(agent, str) and agent else None


def conversation(io, sid, pid=None, pane=None):
    """the conversation of the running session ID: the one its process is in, when Claude Code's file of the process
    names the session's pane (io.conversation, as kit restart reads it), else the hook's file; None when neither
    says. Read before the session is stopped: the process file goes with the process"""
    doc = config_of(io, sid)
    if doc is None:
        return None
    return (io.conversation(pid, doc["folder"], pane) if pid and pane else None) or current(io, sid)


def keep(io, sid, cid=None, ended=None):
    """the record of the session ID that ended, from its config and its conversation CID (else the hook's file),
    written to past/ID.json; ENDED: the time it ended, else the time of the conversation file's last change. A record
    of the same conversation and the oldest beyond KEEP are removed; the record is written only when it is the newest
    of its conversation and among the KEEP newest (one of the sweep has the time of its conversation's last change,
    which may be old). The changes, for the log; [] when the session's conversation is not known or not on the
    machine. A record that cannot be written is said, and the rest goes on"""
    doc = config_of(io, sid)
    cid = cid or current(io, sid)
    if doc is None or cid is None:
        return []
    path = transcript(io, doc["folder"], cid)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return []
    record = {"id": sid, "project": doc["project"], "folder": doc["folder"], "agent": agent_of(doc),
              "keys": doc["keys"], "conversation": cid, "ended": ended or iso(mtime), "words": words(path)}
    kept, dropped, seen = [], [], set()
    for r in sorted([r for r in records(io) if r["id"] != sid] + [record],
                    key=lambda r: (when(r["ended"]), r["id"]), reverse=True):
        if r["conversation"] in seen or len(kept) >= KEEP:
            dropped.append(r)
        else:
            kept.append(r)
            seen.add(r["conversation"])
    if not any(r is record for r in kept):
        return [{"not kept": io.past_file(sid), "conversation": cid,
                 "why": "a newer record of its conversation, or older than the newest %d" % KEEP}]
    try:
        config.write(io.past_file(sid), record)
    except OSError as e:
        io.err.write("kit: the record of the ended session %s is not kept: %s\n" % (sid, why(e)))
        return [{"not kept": io.past_file(sid), "error": why(e)}]
    changes = [{"write": io.past_file(sid), "content": "ended session", "conversation": cid}]
    for r in dropped:
        if io.remove(io.past_file(r["id"])):
            changes.append({"removed": io.past_file(r["id"])})
    return changes


def words(path):
    """the first words a person said in the conversation: the text of its first line "type": "user" that is not
    isMeta and not one of Claude Code's own (they begin with <), its spaces made one, cut to WORDS characters; ""
    when there is none in its first LINES lines. The lines are Claude Code's own, not documented (read on 2026-12-07,
    2.1.337): a line not understood is passed by"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f):
                if n >= LINES:
                    break
                try:
                    text = _said(json.loads(line))
                except ValueError:
                    continue
                if text:
                    text = " ".join(text.split())
                    return text if len(text) <= WORDS else text[:WORDS - 1].rstrip() + "…"
    except OSError:
        pass
    return ""


def _said(d):
    """the text a person wrote, of one line of a conversation; None when the line is not one"""
    if not isinstance(d, dict) or d.get("type") != "user" or d.get("isMeta") or d.get("isCompactSummary"):
        return None
    m = d.get("message")
    c = m.get("content") if isinstance(m, dict) else None
    if isinstance(c, list):
        c = " ".join(x["text"] for x in c if isinstance(x, dict) and x.get("type") == "text"
                     and isinstance(x.get("text"), str))
    if not isinstance(c, str) or not c.strip() or c.lstrip().startswith("<"):
        return None
    return c


def read(io, sid):
    """the record of the ended session ID, when it holds what a bring-back needs; None else"""
    if not plan.ID.fullmatch(sid):
        return None
    try:   # utf-8-sig: a record an editor saved with a byte order mark is read, as the sweep keeps it (_cut)
        r = json.loads(_raw(io.past_file(sid)).decode("utf-8-sig"))
    except (OSError, ValueError):   # a UnicodeDecodeError is a ValueError
        return None
    if not (isinstance(r, dict) and r.get("id") == sid
            and all(isinstance(r.get(k), str) for k in ("project", "folder", "conversation", "ended"))
            and CONVERSATION.fullmatch(r["conversation"]) and when(r["ended"]) is not None
            and isinstance(r.get("keys"), list) and all(isinstance(k, str) for k in r["keys"])
            and (r.get("agent") is None or isinstance(r.get("agent"), str))):
        return None
    return dict(r, words=r["words"] if isinstance(r.get("words"), str) else "")


def records(io):
    """each record of past/ that holds what a bring-back needs, the newest first"""
    try:
        names = os.listdir(io.past)
    except OSError:
        return []
    found = [read(io, f[:-len(".json")]) for f in names if f.endswith(".json")]
    return sorted((r for r in found if r), key=lambda r: (when(r["ended"]), r["id"]), reverse=True)


def shown(io, running):
    """the records to list, the newest first: those whose conversation is on the machine and is not that of a running
    session (RUNNING: their IDs), which kit attach opens already"""
    taken = {current(io, s) for s in running}
    return [r for r in records(io) if r["conversation"] not in taken
            and os.path.isfile(transcript(io, r["folder"], r["conversation"]))]


def _raw(path):
    """the bytes of a regular file; a link is not followed and anything else is not read (OSError): no record is one,
    as the design says, and a FIFO named ID.json does not stop kit list"""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", path)
        return f.read()


def _cut(path):
    """whether PATH is a regular file of past/ that is not JSON at all (a record cut by a crash or a full disk) and is
    still the same file just before it would be removed; a link, a folder, a file not read now (an error of the disk,
    its rights) and any JSON (a record of a newer kit, of another form) are not"""
    try:
        before = os.lstat(path)
        if not stat.S_ISREG(before.st_mode):
            return False
        data = _raw(path)
    except OSError:
        return False
    try:
        json.loads(data.decode("utf-8-sig"))   # a byte order mark of an editor is no cut
        return False
    except (UnicodeDecodeError, ValueError):
        pass
    try:
        now = os.lstat(path)
    except OSError:
        return False
    return (now.st_dev, now.st_ino, now.st_mtime_ns, now.st_size) == \
        (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_size)


def prune(io):
    """the records whose conversation Claude Code removed (after cleanupPeriodDays, 30 days by default), removed, and
    the files past/ID.json that are not JSON at all (_cut), which no list shows; the changes"""
    try:
        names = os.listdir(io.past)
    except OSError:
        names = []
    changes = [{"removed": io.past_file(n[:-5]), "not JSON": True} for n in sorted(names)
               if n.endswith(".json") and plan.ID.fullmatch(n[:-5]) and _cut(io.past_file(n[:-5]))
               and io.remove(io.past_file(n[:-5]))]
    for r in records(io):
        if not os.path.isfile(transcript(io, r["folder"], r["conversation"])) and io.remove(io.past_file(r["id"])):
            changes.append({"removed": io.past_file(r["id"]), "conversation gone": r["conversation"]})
    return changes


def when(text):
    """the time of an ISO text as seconds since the epoch; None when it is not one"""
    try:
        t = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return (t if t.tzinfo else t.astimezone()).timestamp()


def iso(seconds):
    """the time as an ISO text of this machine's zone, as kit.log has it"""
    return datetime.datetime.fromtimestamp(seconds).astimezone().isoformat(timespec="seconds")


def shown_time(record):
    """when the session ended, as YYYY-MM-DD HH:MM of this machine's zone"""
    return datetime.datetime.fromtimestamp(when(record["ended"])).strftime("%Y-%m-%d %H:%M")
