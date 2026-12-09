"""chat.py - kit chat and kit say, the agent page of the panel (control-panel, decision 22): a session's conversation
read from Claude Code's file of it, and a message typed into the session when it is idle. The file is Claude Code's
own and not documented: its form was read on the staging on 2026-12-06 (2.1.337), and what is not known in it is
not shown. Nothing here reads the screen for the conversation, and nothing types into a session at work."""
import collections, json, os, re

from kit import config
from kit.sessions import start, tmux

MOST = 200            # messages printed of one read: the newest
TEXT_MOST = 10000     # characters of a message's text
TOOL_MOST = 200       # characters of a tool call's line
OUT_MOST = 2000000    # characters of the lines printed of one read, under the centre's tail of 2,500,000
SAY_MAX = 40000       # bytes of a text typed: the centre's bound of a text
SHOWN_ROUNDS, SHOWN_PAUSE = 20, 0.25   # a typed text is waited for in the prompt up to 5 seconds before Enter
BEGAN_ROUNDS = 20                      # and the turn's start after Enter, as long, by the same pause
BEGAN = "its turn began"
INPUTS = ("description", "command", "file_path", "pattern", "url", "query", "prompt")
STATE = re.compile(r"[a-z_]{1,20}")
AFTER = re.compile(r"([A-Za-z0-9-]{1,64}):([0-9]{1,15})")
PASTED = re.compile(r'\n?</?pasted_content id="[^"]*">\n?')          # a long paste, as Claude Code keeps it
COMMAND = re.compile(r"\s*<command-name>(.*?)</command-name>", re.S)
ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
LOCAL = ("<local-command-", "<bash-stdout", "<bash-stderr",          # the output of a command of the owner's,
         "<task-notification>")                                       # and the notice of a task's end
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")                      # all but a line break and a tab
NOT_IDLE_WORDS = "not idle: at work, at a question, or a message typed and not sent"


def _session(io, cmd, sid):
    """(the session's folder, its pane or None), or the exit code with the message written"""
    if dict(tmux.sessions(io)).get(sid) is None:
        io.err.write("kit %s: no session %s of the kit (kit list)\n" % (cmd, sid))
        return 2
    try:
        doc = config.read_json(io.session_file(sid))
        if not isinstance(doc, dict) or doc.get("id") != sid or not isinstance(doc.get("folder"), str):
            raise config.ConfigError("%s is not the config of the session %s" % (io.session_file(sid), sid))
    except config.ConfigError as e:
        io.err.write("kit %s: %s\n" % (cmd, e))
        return 1
    return doc["folder"], tmux.pane(io, sid)


def _cut(text, most):
    return (text, False) if len(text) <= most else (text[:most], True)


def _tool(block):
    """a tool call as one line: its name and the first of the known words of its input"""
    name = block.get("name") if isinstance(block.get("name"), str) else "tool"
    given = block.get("input") if isinstance(block.get("input"), dict) else {}
    said = next((given[k] for k in INPUTS if isinstance(given.get(k), str) and given[k].strip()), "")
    line = " ".join((name + ": " + said.strip() if said else name).split())
    return _cut(line, TOOL_MOST)[0]


def _owners(text):
    """the owner's text as he typed it: a long paste out of its wrapping, a slash command as its name and its
    arguments; None for the output of a command"""
    if text.lstrip().startswith(LOCAL):
        return None
    m = COMMAND.match(text)
    if m:
        args = ARGS.search(text)
        return (m.group(1).strip() + " " + (args.group(1).strip() if args else "")).strip()
    return PASTED.sub("\n", text).strip("\n")


def message(entry):
    """one line of the conversation file as a message of the chat, or None when it is none"""
    if not isinstance(entry, dict) or entry.get("type") not in ("user", "assistant") \
            or entry.get("isSidechain") or entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    origin = entry.get("origin")   # 2.1.337: {"kind": "human"} for what the owner typed, another kind for a notice
    if entry["type"] == "user" and isinstance(origin, dict) and origin.get("kind") != "human":
        return None
    content = (entry.get("message") or {}).get("content") if isinstance(entry.get("message"), dict) else None
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    if not isinstance(blocks, list):
        return None
    mine = entry["type"] == "user"
    texts, tools, pictures = [], [], 0
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and isinstance(b.get("text"), str):
            said = _owners(b["text"]) if mine else b["text"].strip("\n")
            if said:
                texts.append(said)
        elif b.get("type") == "image":
            pictures += 1
        elif b.get("type") == "tool_use" and not mine:
            tools.append(_tool(b))
    if not texts and not tools and not pictures:
        return None
    text, cut = _cut("\n\n".join(texts), TEXT_MOST)
    found = {"who": "you" if mine else "agent", "text": text, "tools": tools, "pictures": pictures, "cut": cut}
    if isinstance(entry.get("timestamp"), str):
        found["time"] = entry["timestamp"][:40]
    return found


def read(path, start_at):
    """(the messages of the file from the byte start_at, the newest MOST, each with "at"; how many were left out
    before them; the byte the next read starts at). A line not ended is left for the next read. A byte that is not
    the start of a line (the file is not the one of the last read) reads the file from its start"""
    kept, seen = collections.deque(maxlen=MOST), 0
    with open(path, "rb") as f:
        if start_at:
            f.seek(start_at - 1)
            if f.read(1) != b"\n":
                start_at = 0
        at = start_at
        f.seek(start_at)
        for line in f:
            if not line.endswith(b"\n"):
                break
            try:
                found = message(json.loads(line))
            except ValueError:
                found = None
            if found is not None:
                kept.append(dict(found, at=at))
                seen += 1
            at += len(line)
    return list(kept), seen - len(kept), at


def chat(io, args):
    """kit chat ID [--after CONVERSATION:N]: the session's conversation as JSON lines, the messages and then the
    head (decision 22)"""
    after = None
    if len(args) == 3 and args[1] == "--after" and AFTER.fullmatch(args[2]):
        after = AFTER.fullmatch(args[2]).groups()
    elif len(args) != 1:
        io.err.write("kit chat: needs the ID of a session (kit list), and then --after CONVERSATION:N, the "
                     "conversation and the byte the last read gave\n")
        return 2
    sid = args[0]
    got = _session(io, "chat", sid)
    if isinstance(got, int):
        return got
    folder, pane = got
    pid = tmux.pid(io, pane) if pane else None
    cid = io.conversation(pid, folder, pane) if pid else None
    state = (io.process(pid) or {}).get("status") if pid else None
    head = {"session": sid, "conversation": cid, "state": state if isinstance(state, str) and STATE.fullmatch(state)
            else None, "next": 0, "more": 0}
    found = []
    if cid:
        path = os.path.join(io.chats(folder), cid + ".jsonl")
        try:
            size = os.path.getsize(path)
            begin = int(after[1]) if after and after[0] == cid and int(after[1]) <= size else 0
            found, head["more"], head["next"] = read(path, begin)
        except OSError as e:
            io.err.write("kit chat: %s: %s\n" % (path, e.strerror or e))
            return 1
    lines, room = [], OUT_MOST
    for m in reversed(found):   # the newest first, until the bound: the older ones are counted in more
        line = json.dumps(m, ensure_ascii=False, separators=(",", ":")) + "\n"
        if len(line) > room:
            break
        lines.append(line)
        room -= len(line)
    head["more"] += len(found) - len(lines)
    head["count"] = len(lines)
    for line in reversed(lines):
        io.out.write(line)
    io.out.write(json.dumps(head, ensure_ascii=False, separators=(",", ":")) + "\n")
    return 0


def say(io, args):
    """kit say ID TEXT: the text typed into the session's pane and sent, only when the session is idle; TEXT -:
    read from the input. 0 sent, 75 not idle (nothing typed), 2 a wrong text or session, 1 tmux failed or the text
    did not show in the prompt (no Enter was sent). When sent, the output says "its turn began" once the session
    was seen to take the text (panel-orchestrator, R7); when it was not seen in 5 seconds, the error output says
    so, and the code is 0 all the same: Enter was sent"""
    if len(args) != 2:
        io.err.write('kit say: needs the ID of a session (kit list) and the text: kit say ID "TEXT", or - to read '
                     "it from the input\n")
        return 2
    sid, text = args
    if text == "-":
        text = io.inp.read()
    text = text.replace("\r\n", "\n").strip("\n")
    size = len(text.encode("utf-8", "replace"))
    if not text.strip() or size > SAY_MAX or CONTROL.search(text):
        io.err.write("kit say: the text: from 1 to %d bytes, with no control character but a line break and a "
                     "tab\n" % SAY_MAX)
        return 2
    if text.lstrip().startswith("!"):   # Claude Code's shell mode (measured with ! first; blanks before it too, to be safe):
        # its prompt is not the one read here, and the text would stay typed there
        io.err.write("kit say: a text that begins with ! is a command of the shell in Claude Code; it is not typed "
                     "from here: kit attach %s\n" % sid)
        return 2
    got = _session(io, "say", sid)
    if isinstance(got, int):
        return got
    ready = start.idle(io, sid)
    if not ready:
        io.err.write("kit say: %s is %s; nothing was typed\n" % (
            sid, "a session with no pane of its own" if ready is None else NOT_IDLE_WORDS))
        return 1 if ready is None else start.NOT_IDLE
    pane, name = got[1], "kit-say-" + sid
    rc, _, err = io.tmux_input(["load-buffer", "-b", name, "-"], text)
    if rc == 0:
        rc, _, err = io.tmux(["paste-buffer", "-p", "-d", "-b", name, "-t", pane])
    if rc != 0:
        io.tmux(["delete-buffer", "-b", name])
        io.err.write("kit say: tmux: %s; nothing was sent\n" % (err or "").strip())
        return 1
    for n in range(SHOWN_ROUNDS):
        if _shown(io, pane):
            break
        io.pause(SHOWN_PAUSE)
    else:
        io.err.write("kit say: the text did not show in the prompt of %s; Enter was not sent: kit attach %s\n"
                     % (sid, sid))
        return 1
    rc, _, err = io.tmux(["send-keys", "-t", pane, "Enter"])
    if rc != 0:
        io.log({"command": "say", "session": sid, "bytes": size, "exit": 1})
        io.err.write("kit say: tmux: %s; the text is typed and not sent: kit attach %s\n" % (err.strip(), sid))
        return 1
    began = _began(io, pane)
    io.log({"command": "say", "session": sid, "bytes": size, "exit": 0, "began": began})
    if not began:
        io.err.write("kit say: Enter was sent, and %s was not seen to take the text in 5 seconds: kit chat %s\n"
                     % (sid, sid))
    io.out.write("sent to %s%s\n" % (sid, "; " + BEGAN if began else ""))
    return 0


def _began(io, pane):
    """whether the session took the text after Enter: the screen shows it at work, Claude Code's file of the
    process says busy, or the prompt no longer holds a typed text (it went into the conversation). Read up to
    BEGAN_ROUNDS times, SHOWN_PAUSE apart"""
    pid = tmux.pid(io, pane)
    for n in range(BEGAN_ROUNDS):
        if n:
            io.pause(SHOWN_PAUSE)
        rc, screen, _ = io.tmux(["capture-pane", "-p", "-e", "-t", pane])
        if rc == 0 and (start.BUSY in start.ESCAPE.sub("", screen) or not _holds(screen)):
            return True
        if pid and (io.process(pid) or {}).get("status") == "busy":
            return True
    return False


def _shown(io, pane):
    """whether the pane's prompt holds a typed text: the paste arrived. The prompt's box is not closed under its
    line when the text has more lines than one, so only the line of RULE above it is asked"""
    rc, screen, _ = io.tmux(["capture-pane", "-p", "-e", "-t", pane])
    return rc == 0 and _holds(screen)


def _holds(screen):
    """whether a screen's prompt holds a typed text, under its line of RULE"""
    lines = screen.splitlines()
    plain = [start.ESCAPE.sub("", line) for line in lines]
    return any(plain[i].startswith(start.PROMPT) and start._rule(plain[i - 1]) and start.typed(lines[i])
               for i in range(1, len(lines)))
