"""mcp.py - kit mcp: a session's MCP servers. The kit's config holds them in its layers (mcp_servers of the
machine's session, of a group agents.NAME and of a project's entry, joined by the servers' names at a start):
kit mcp add, take and remove write one server of one layer in one pass (config.server_change), then name the
running sessions that would differ at a new start; none is restarted. Claude Code's own files hold others: the
lists read only their names (under mcpServers of ~/.claude.json and of the .mcp.json files), and kit mcp remove
NAME SCOPE removes one by Claude Code's own command; the kit writes no file of Claude Code's. No value of a server
is printed, and the log has its type and fingerprints (plan.servers). The OpenSpec change mcp-in-config."""
import json, json.decoder, json.scanner, os

from kit import config, plan
from kit.io import why
from kit.sessions import mcpfiles, start, tmux

SCOPES = ("user", "local", "project")
LAYERS = {"--session": "session", "--agent": "agents", "--project": "projects"}
REMOTE = ("http", "sse", "ws")          # the types of a server Claude Code may keep a sign-in for
USAGE = """\
usage: kit mcp list [PROJECT [--agent NAME]]
       kit mcp add NAME LAYER [--file FILE] [--replace]
       kit mcp take NAME user LAYER
       kit mcp remove NAME LAYER
       kit mcp remove NAME user | kit mcp remove NAME local|project FOLDER
LAYER is --session, --agent NAME or --project NAME
"""


def _table(io, head, rows):
    io.out.write("%-24s %-8s %s\n" % head)
    for name, scope, folder in rows:
        line = "%-24s %-8s %s" % (mcpfiles.shown(name), scope, mcpfiles.shown(folder or ""))
        io.out.write(line.rstrip() + "\n")


def _user(io):
    """(the user's config brought to the kit's version, the kit's defaults); with no file, an empty config"""
    kit = config.defaults()
    if not io.exists(io.config):
        return {}, kit
    return config.read(io.config, kit)


def _list(io, args):
    if len(args) not in (0, 1, 3) or (len(args) == 3 and args[1] != "--agent"):
        io.err.write(USAGE)
        return 2
    try:
        user, kit = _user(io)
    except config.ConfigError as e:
        io.err.write("kit mcp list: %s\n" % e)
        return 2
    if args:
        return _project_list(io, user, kit, args[0], {"agent": args[2]} if len(args) == 3 else {})
    rows = [(n, "session") for n in user.get("session", {}).get("mcp_servers", {})]
    for group in ("agents", "projects"):
        for owner in sorted(user.get(group, {})):
            rows += [(n, config.layer_word(group, owner)) for n in user[group][owner].get("mcp_servers", {})]
    if rows:
        io.out.write("%-24s %s\n" % ("NAME", "LAYER"))
        for name, layer in rows:
            io.out.write("%-24s %s\n" % (name, layer))
        io.out.write("remove one: kit mcp remove NAME --session|--agent NAME|--project NAME\n")
    else:
        io.out.write("no MCP server in the kit's config\n")
    io.out.write("\n")
    found = mcpfiles.servers(io)
    if not found:
        io.out.write("no MCP server in Claude Code's files\n")
        return 0
    _table(io, ("NAME", "SCOPE", "FOLDER"), found)
    io.out.write("remove one: kit mcp remove NAME SCOPE [FOLDER]\n")
    return 0


def _project_list(io, user, kit, name, layer):
    """kit mcp list PROJECT [--agent NAME]: the servers a session of the project holds, as its own agent or as NAME"""
    entry = config.project(user, name)
    if entry is None:
        io.err.write("kit mcp list: no project %s in the config (kit mcp list names the config's layers)\n"
                     % mcpfiles.shown(name))
        return 2
    try:
        f = plan.fields_of(config.fields(kit, user, name, layer, io.agent, io.agent_files), layer)
    except config.ConfigError as e:
        io.err.write("%s\n" % e)
        return 2
    except OSError as e:
        io.err.write("kit mcp list: %s\n" % why(e))
        return 1
    rows = mcpfiles.held(io, f, io.expand(entry.get("folder") or os.path.join(io.root, name)))
    if rows:
        _table(io, ("NAME", "FROM", "FOLDER"), rows)
    else:
        io.out.write("no MCP server\n")
    io.out.write("strict: %s\n" % ("yes" if f.get("mcp_strict") else "no"))
    return 0


class _Twice(ValueError):
    """an object with a key twice, at the place of its {"""


class _Constant(ValueError):
    """NaN or Infinity: Python's reader takes them, and JSON and Claude Code do not"""


def _constant(word):
    raise _Constant(word)


def _object(s_and_end, strict, scan_once, object_hook, object_pairs_hook, memo=None):
    pairs, end = json.decoder.JSONObject(s_and_end, strict, scan_once, None, list, memo)
    if len({k for k, _ in pairs}) != len(pairs):
        raise _Twice(s_and_end[1] - 1)
    return dict(pairs), end


def _place(text, pos):
    return "line %d, column %d" % (text.count("\n", 0, pos) + 1, pos - text.rfind("\n", 0, pos))


def _server_of(io, path):
    """the server's object, as the value of one name in .mcp.json, read from the file (None: the standard input).
    ConfigError names the file, and the line and the column of a mistake, and no part of its text"""
    where = path if path is not None else "the standard input"
    try:
        if path is None:
            if io.inp is None:
                raise config.ConfigError("%s: there is none" % where)
            text = io.inp.read()
        else:
            with open(io.expand(path), encoding="utf-8") as f:
                text = f.read()
    except OSError as e:
        raise config.ConfigError("%s: %s" % (where, e.strerror or "cannot be read"))
    except UnicodeDecodeError:
        raise config.ConfigError("%s: not UTF-8 text" % where)
    reader = json.JSONDecoder(parse_constant=_constant)
    reader.parse_object = _object
    reader.scan_once = json.scanner.py_make_scanner(reader)
    try:
        doc = reader.decode(text)
    except json.JSONDecodeError as e:
        raise config.ConfigError("%s: %s: not JSON" % (where, _place(text, e.pos)))
    except _Twice as e:
        raise config.ConfigError("%s: %s: an object with a key twice" % (where, _place(text, e.args[0])))
    except _Constant:
        raise config.ConfigError("%s: not JSON: NaN and Infinity are no numbers of JSON" % where)
    except (ValueError, RecursionError):
        raise config.ConfigError("%s: not JSON" % where)
    if not isinstance(doc, dict) or not doc:
        raise config.ConfigError("%s: no server: the text must be a JSON object with the server's fields, as the "
                                 "value of one name in .mcp.json" % where)
    return doc


def _layer(io, cmd, words, options=()):
    """((group, owner), {option: value}) of the words after a server's name: one layer's key, and the options
    (--file FILE, --replace) the command takes; None with the message written"""
    keys, opts, i = [], {}, 0
    while i < len(words):
        w, v = words[i], words[i + 1:i + 2]
        if w == "--session":
            keys.append(("session", None))
        elif w in LAYERS and v and not v[0].startswith("--"):
            keys.append((LAYERS[w], v[0]))
        elif w == "--file" and w in options and v and not v[0].startswith("--") and w not in opts:
            opts[w] = v[0]
        elif w == "--replace" and w in options and w not in opts:
            opts[w] = True
        else:
            io.err.write(USAGE)
            return None
        i += 1 if w in ("--session", "--replace") else 2
    if len(keys) != 1:
        io.err.write("kit mcp %s: one layer's key, and one only: --session, --agent NAME or --project NAME\n" % cmd)
        return None
    return keys[0], opts


def _key_words(group, owner):
    return "--session" if group == "session" else "--%s %s" % (group[:-1], owner)


def _named(io, cmd, name):
    """whether the server's name has the form of a name of the config; the message written when not"""
    if config.NAME.fullmatch(name):
        return True
    io.err.write("kit mcp %s: %s: a server's name in the config has letters, digits and . _ -, and starts with "
                 "neither . nor -\n" % (cmd, mcpfiles.shown(name)))
    return False


def _write(io, cmd, name, group, owner, server, decide):
    """config.server_change, its refusal or its failure written: (the exit code, the user's config, whether the file
    was written, the kit's defaults); the code is None when the change was made or there was nothing to make"""
    try:
        kit = config.defaults()
        user, written, kept = config.server_change(io.config, kit, group, owner, name, server, decide,
                                                   list(io.agent_files()))
    except config.ConfigError as e:
        io.err.write("kit mcp %s: %s\n" % (cmd, e))
        return 2, None, False, None
    except OSError as e:
        io.err.write("kit mcp %s: %s\n" % (cmd, why(e)))
        return 1, None, False, None
    if kept:
        io.out.write("kit mcp %s: the config was brought to the kit's version; the file as it was is kept as %s\n"
                     % (cmd, kept))
    return None, user, written, kit


def _opencode(io, kit, user):
    """the projects of the config that, as their own agent or as an agent their autostart names, have the engine
    OpenCode and a server: a start of such a one is refused. A project whose fields cannot be reckoned is left out;
    its start says why"""
    found = []
    for name in sorted(user.get("projects", {})):
        auto = user["projects"][name].get("autostart")
        for agent in [None] + (list(auto) if isinstance(auto, list) else []):
            layer = {"agent": agent} if agent else {}
            try:
                f = plan.fields_of(config.fields(kit, user, name, layer, io.agent, io.agent_files), layer)
            except (config.ConfigError, OSError):
                continue
            if f.get("engine") == "opencode" and f.get("mcp_servers"):
                found.append(name)
                break
    return found


def _kept(io, sid):
    """(the project, the keys of its start, its servers as kept) of a running session, from its file
    sessions/ID.json; None when the file is gone or does not hold them"""
    try:
        doc = config.read_json(io.session_file(sid))
        project, keys, kept = doc.get("project"), doc.get("keys"), doc["config"]["mcp_servers"]
    except (config.ConfigError, OSError, ValueError, RecursionError, KeyError, TypeError, AttributeError):
        return None
    if doc.get("id") != sid or not isinstance(kept, dict) or not isinstance(keys, list) \
            or not all(isinstance(k, str) for k in keys):
        return None
    return project, keys, kept


def _differs(io, kit, user, sid, name):
    """whether the servers kit restart ID would give the session now (its kept keys over its project's present
    fields) differ from those it was started with; None when that cannot be told: its file is gone or cannot be
    read, its project or its agent is no more"""
    kept = _kept(io, sid)
    if kept is None or kept[0] != name or config.project(user, name) is None:
        return None
    try:
        layer = plan.parse_start([name] + start._again(kept[1], sid))[2]
        f = plan.fields_of(config.fields(kit, user, name, layer, io.agent, io.agent_files), layer)
    except (config.ConfigError, plan.PlanError, OSError):
        return None
    return plan.servers(f.get("mcp_servers") or {}) != kept[2]


def _after(io, cmd, kit, user, added):
    """after a write: the projects of OpenCode the servers now reach (added: for add and take), and the running
    sessions that would differ at a new start"""
    for name in _opencode(io, kit, user) if added else ():
        io.out.write("kit mcp %s: a start of %s is refused while it has an MCP server (its engine is opencode); "
                     "put the server into a narrower layer: --project NAME or --agent NAME\n" % (cmd, name))
    try:
        found = tmux.running(io)
    except OSError:
        found = None
    if found is None:
        io.out.write("kit mcp %s: the running sessions could not be read (tmux); each gets the change at its next "
                     "start (kit list, kit restart ID)\n" % cmd)
        return
    told = [(sid, name, _differs(io, kit, user, sid, name)) for sid, name in found]
    differ = [(sid, name) for sid, name, d in told if d]
    untold = [(sid, name) for sid, name, d in told if d is None]
    if differ:
        io.out.write("kit mcp %s: these running sessions would differ at a new start; each runs on as it is until "
                     "then:\n" % cmd)
        for sid, name in differ:
            io.out.write("  kit restart %-6s %s\n" % (sid, name))
    if untold:
        io.out.write("kit mcp %s: of these running sessions it cannot be told (their kept file, project or agent "
                     "is gone):\n" % cmd)
        for sid, name in untold:
            io.out.write("  %-18s %s\n" % (sid, name))
    if not differ and not untold:
        io.out.write("kit mcp %s: no running session would differ; a session gets the change at its next start\n"
                     % cmd)


def _add(io, name, words):
    parsed = _layer(io, "add", words, ("--file", "--replace"))
    if parsed is None or not _named(io, "add", name):
        return 2
    (group, owner), opts = parsed
    word = config.layer_word(group, owner)
    path = opts.get("--file")
    if path is None and io.inp is not None and io.inp.isatty():
        io.err.write("kit mcp add: the server's object is read from --file FILE, or from the standard input, which "
                     "is a terminal here\n")
        return 2
    try:
        server = _server_of(io, path)
    except config.ConfigError as e:
        io.err.write("kit mcp add: %s\n" % e)
        return 2

    def decide(have):
        if have is not None and not opts.get("--replace"):
            raise config.ConfigError("%s has a server %s already; --replace writes over it" % (word, name))

    rc, user, _, kit = _write(io, "add", name, group, owner, server, decide)
    if rc is not None:
        return rc
    io.log(plan.shown({"command": "mcp add", "name": name, "layer": word, "mcp_servers": {name: server}}))
    io.out.write("kit mcp add: %s written into %s of %s\n" % (name, word, io.config))
    _after(io, "add", kit, user, True)
    return 0


def _not_there(io, group, owner, name, word):
    """the message of a server the layer does not have; of an agent's, whether its description file has it"""
    said = "%s has no server %s (kit mcp list)" % (word, name)
    if group == "agents":
        try:
            desc = io.agent(owner)
        except config.ConfigError:
            desc = None
        if isinstance(desc, dict) and name in (desc.get("mcp_servers") or {}):
            said = "%s has no server %s; the agent's description file %s has it, and the kit does not write that " \
                   "file" % (word, name, io.agent_files().get(owner))
    return said


def _remove(io, name, words):
    parsed = _layer(io, "remove", words)
    if parsed is None or not _named(io, "remove", name):
        return 2
    (group, owner), _ = parsed
    word = config.layer_word(group, owner)

    def decide(have):
        if have is None:
            raise config.ConfigError(_not_there(io, group, owner, name, word))

    rc, user, _, kit = _write(io, "remove", name, group, owner, None, decide)
    if rc is not None:
        return rc
    io.log({"command": "mcp remove", "name": name, "layer": word})
    io.out.write("kit mcp remove: %s taken out of %s of %s\n" % (name, word, io.config))
    _after(io, "remove", kit, user, False)
    return 0


def _take(io, name, words):
    if not words or words[0] not in SCOPES:
        io.err.write(USAGE)
        return 2
    if words[0] != "user":
        io.err.write("kit mcp take: only a server of the user's scope is taken into the config; a %s server stays "
                     "in Claude Code's files (kit mcp remove NAME %s FOLDER)\n" % (words[0], words[0]))
        return 2
    parsed = _layer(io, "take", words[1:])
    if parsed is None or not _named(io, "take", name):
        return 2
    (group, owner), _ = parsed
    word = config.layer_word(group, owner)
    state = mcpfiles.doc(io.claude_state)
    found = state.get("mcpServers") if isinstance(state, dict) else None
    server = found.get(name) if isinstance(found, dict) else None
    if server is None:
        io.err.write("kit mcp take: no server %s in Claude Code's user scope (kit mcp list)\n" % name)
        return 2
    try:
        json.dumps(server, allow_nan=False)
        fit = isinstance(server, dict) and bool(server)
    except (ValueError, RecursionError):
        fit = False
    if not fit:
        io.err.write("kit mcp take: the server %s of Claude Code's user scope is no object the config takes\n" % name)
        return 2

    def decide(have):
        if have is None:
            return True
        if json.dumps(have, sort_keys=True) == json.dumps(server, sort_keys=True):
            return False
        raise config.ConfigError("%s has another server %s; take that one out first: kit mcp remove %s %s"
                                 % (word, name, name, _key_words(group, owner)))

    rc, user, written, kit = _write(io, "take", name, group, owner, server, decide)
    if rc is not None:
        return rc
    removed, out, err = io.claude(["mcp", "remove", name, "-s", "user"], io.home)
    io.log(plan.shown({"command": "mcp take", "name": name, "layer": word, "mcp_servers": {name: server},
                       "written": written, "exit": removed}))
    if removed != 0:
        io.out.write(out)
        io.err.write(err)
        io.err.write("kit mcp take: %s is in %s of the config and still in Claude Code's user scope: Claude Code's "
                     "removal failed; run the command again\n" % (name, word))
    elif written:
        io.out.write("kit mcp take: %s moved from Claude Code's user scope into %s of %s\n" % (name, word, io.config))
    else:
        io.out.write("kit mcp take: %s was in %s already, the same; removed from Claude Code's user scope\n"
                     % (name, word))
    if server.get("type") in REMOTE:
        io.out.write("kit mcp take: %s is a server of the type %s: its sign-in may be asked again in the session\n"
                     % (name, server["type"]))
    if written:
        _after(io, "take", kit, user, True)
    return 0 if removed == 0 else 1


def mcp(io, args):
    if args[:1] == ["list"]:
        return _list(io, args[1:])
    if len(args) >= 3 and args[0] == "add":
        return _add(io, args[1], args[2:])
    if len(args) >= 3 and args[0] == "take":
        return _take(io, args[1], args[2:])
    if len(args) >= 3 and args[0] == "remove" and args[2].startswith("--"):
        return _remove(io, args[1], args[2:])
    if args[:1] != ["remove"] or len(args) not in (3, 4) or args[2] not in SCOPES \
            or (len(args) == 4) != (args[2] != "user") or any(w.startswith("--") for w in args[3:]):
        io.err.write(USAGE)
        return 2
    name, scope = args[1], args[2]
    folder = os.path.abspath(io.expand(args[3])) if len(args) == 4 else None
    if (name, scope, folder) not in mcpfiles.servers(io):
        io.err.write("kit mcp remove: no server %s of the scope %s%s (kit mcp list)\n"
                     % (mcpfiles.shown(name), scope, " in " + mcpfiles.shown(folder) if folder else ""))
        return 2
    argv = ["claude", "mcp", "remove", name, "-s", scope]
    rc, out, err = io.claude(argv[1:], folder or io.home)
    io.out.write(out)
    io.err.write(err)
    io.log({"command": "mcp remove", "server": name, "scope": scope, "folder": folder, "argv": argv,
            "exit": rc, "changes": [{"removed": {"mcp_server": name, "scope": scope, "folder": folder}}] if rc == 0
            else []})
    return 0 if rc == 0 else 1
