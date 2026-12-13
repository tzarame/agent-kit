"""wrap.py - kit wrap [--agent NAME] -- COMMAND ARGS...: Claude Code started by another program (Paseo's daemon runs
it through the Agent SDK) as the kit starts a session. The project is the one of the config whose folder is the
working folder; COMMAND gets the program's own ARGS and then the kit's flags and environment for that project, and
replaces the kit. Nothing is written and no tmux session is made. A folder that is no project of the config starts
COMMAND unchanged; a project whose plan fails starts nothing, and the reason is on the error stream."""
import json, os

from kit import config, plan
from kit.io import why
from kit.sessions import run, start

# flags of the kit's plan that are the starting program's to give, with the count of their values: the conversation
# and its name, Remote Control, the permission mode
HOSTS = {"--continue": 0, "--resume": 1, "--name": 1, "--remote-control": 0,
         "--remote-control-session-name-prefix": 1, "--permission-mode": 1}
# flags the starting program's choice wins: when it gives one, the kit's is left out
CHOSEN = {"--model": 1, "--effort": 1, "--fallback-model": 1}
USAGE = "usage: kit wrap [--agent NAME] -- COMMAND ARGS...\n"


def has(args, flag):
    return any(a == flag or a.startswith(flag + "=") for a in args)


def kit_flags(doc, given):
    """the flags of the session's config that go after the program's own: without the command, the ones of HOSTS,
    and the ones of CHOSEN the program gave; the MCP servers as a text, since their file is not written"""
    argv, out, i = doc["argv"], [], 1
    while i < len(argv):
        a = argv[i]
        i += 1
        if a in HOSTS:
            i += HOSTS[a]
        elif a in CHOSEN and has(given, a):
            i += CHOSEN[a]
        elif a == "--mcp-config":
            out += [a, json.dumps(doc["mcp"]["content"], ensure_ascii=False, separators=(",", ":"))]
            i += 1
        else:
            out.append(a)
    return out


def _settings(args):
    """(the index, the text, the count of words) of --settings in args, or None"""
    for i, a in enumerate(args):
        if a == "--settings" and i + 1 < len(args):
            return i, args[i + 1], 2
        if a.startswith("--settings="):
            return i, a.split("=", 1)[1], 1
    return None


def one_settings(given, flags):
    """(given, flags) with one --settings between them: the kit's JSON with the program's over it, key by key and,
    where both hold an object, name by name. A program's --settings that is a file's path is kept alone, and the
    kit's is left out: one text cannot hold both"""
    g, k = _settings(given), _settings(flags)
    if not (g and k):
        return given, flags
    try:
        theirs, ours = json.loads(g[1]), json.loads(k[1])
        if not (isinstance(theirs, dict) and isinstance(ours, dict)):
            raise ValueError
    except ValueError:
        return given, flags[:k[0]] + flags[k[0] + k[2]:]
    both = dict(ours)
    for key, value in theirs.items():
        both[key] = dict(ours[key], **value) if isinstance(value, dict) and isinstance(ours.get(key), dict) else value
    text = json.dumps(both, ensure_ascii=False, separators=(",", ":"))
    return given[:g[0]] + given[g[0] + g[2]:], flags[:k[0]] + ["--settings", text] + flags[k[0] + k[2]:]


def project_of(io, folder):
    """the name of the config's project whose folder is this one, or None"""
    if not io.exists(io.config):
        return None
    user = config.read_json(io.config)
    here = os.path.realpath(folder)
    for name, entry in (user.get("projects") or {}).items():
        if isinstance(entry, dict) and os.path.realpath(
                io.expand(entry.get("folder") or os.path.join(io.root, name))) == here:
            return name
    return None


def wrap(io, args, cwd=None):
    if "--" not in args:
        io.err.write(USAGE)
        return 2
    keys, command = args[:args.index("--")], args[args.index("--") + 1:]
    if not command or not (keys == [] or len(keys) == 2 and keys[0] == "--agent"):
        io.err.write(USAGE)
        return 2
    try:
        name = project_of(io, cwd or os.getcwd())
        if name is None:
            io.exec(command, io.environ)

        def replace(doc):
            if doc["config"]["engine"] != "claude":
                raise plan.PlanError("kit wrap: the engine %s of the agent is not started this way"
                                     % doc["config"]["engine"])
            ours = kit_flags(doc, command[1:])
            given, flags = one_settings(command[1:], ours)
            if has(ours, "--settings") and not has(flags, "--settings"):
                io.err.write("kit wrap: the program's --settings is no JSON object, so it is kept alone and the "
                             "kit's settings are left out\n")
            io.exec(command[:1] + given + flags, run.with_bin(run.child_env(io.environ, doc), io.home))

        return start.start(io, [name, start.KNOWN, "--dry-run"] + keys, only=replace)
    except plan.PlanError as e:
        io.err.write("%s\n" % e)
        return 2
    except (config.ConfigError, OSError, ValueError) as e:
        io.err.write("kit wrap: %s\n" % why(e))
        return 1
