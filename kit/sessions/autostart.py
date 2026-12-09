"""autostart.py - kit autostart [--dry-run]: a session of each project whose entry in the config has "autostart":
true and that has no session of the kit running, started as kit start starts it and not opened. "autostart": [AGENTS]
is a session for each agent named, as kit start PROJECT --agent A; with two agents or more each with --new too,
since a session without it continues the folder's last conversation, which may be another agent's. The user's unit that
kit setup-files writes (kit/machine.py) runs it when the machine starts. Each start writes its own record to kit.log; the autostart's record
names the projects started, the ones already running and the ones that failed. A dry run shows each start's dry run
and changes nothing.

kit autostart list [--json] says the autostart of each project of the config, and kit autostart on PROJECT [AGENT...]
or off PROJECT sets it in the user's file (the panel's place for it, control-panel 4.14)."""
import json

from kit import config
from kit.sessions import start, tmux

USAGE = "usage: kit autostart [--dry-run] | list [--json] | on PROJECT [AGENT...] | off PROJECT\n"


def _agent(io, sid):
    """the agent of a running session, from its config sessions/ID.json; None when it has none or no file"""
    try:
        return config.read_json(io.session_file(sid))["config"].get("agent")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, config.ConfigError):
        return None


def _said(value):
    """the words of an autostart: off, on (the project's own agent), or the agents named"""
    return "off" if not value else "on" if value is True else "on, as " + ", ".join(value)


def _known(io, user):
    """the agents a project may start with: those of the kit's sources and of the config"""
    return sorted(set(io.agent_files()) | set(user.get("agents", {})))


def _list(io, rest):
    """kit autostart list [--json]: each project of the config and its autostart; --json, for the panel: one line
    {"projects": [{"project", "autostart": false, true or [AGENTS]}], "agents": [the agents known]}"""
    if rest not in ([], ["--json"]):
        io.err.write(USAGE)
        return 2
    user = {}
    if io.exists(io.config):
        try:
            user = config.read(io.config)[0]
        except config.ConfigError as e:
            io.err.write("kit autostart: %s\n" % e)
            return 2
    projects = [{"project": n, "autostart": e.get("autostart", False)} for n, e in sorted(user.get("projects", {}).items())]
    if rest:
        io.out.write(json.dumps({"projects": projects, "agents": _known(io, user)}) + "\n")
        return 0
    if not projects:
        io.out.write("kit autostart: no project in %s\n" % io.config)
    width = max([len(p["project"]) for p in projects] + [0])
    for p in projects:
        io.out.write("%s  %s\n" % (p["project"].ljust(width), _said(p["autostart"])))
    return 0


def _set(io, word, rest):
    """kit autostart on PROJECT [AGENT...] | off PROJECT: the project's autostart in the user's file, which is first
    brought to the kit's version as a start brings it; on with no agent is the project's own agent"""
    if not rest or (word == "off" and len(rest) != 1):
        io.err.write(USAGE)
        return 2
    name, agents = rest[0], rest[1:]
    if not io.exists(io.config):
        io.err.write("kit autostart: no config %s; kit start %s makes it\n" % (io.config, name))
        return 2
    try:
        user, kit = config.read(io.config)
        if name not in user.get("projects", {}):
            raise config.ConfigError("no project %s in %s; kit start %s adds it" % (name, io.config, name))
        if len(set(agents)) != len(agents):
            raise config.ConfigError("an agent named twice: each once")
        for a in agents:
            config.agent(user, a, io.agent, io.agent_files())
        value = None if word == "off" else agents or True
        moves = config.upgrade(io.config, kit)
        config.set_autostart(io.config, name, value, kit)
    except (config.ConfigError, OSError, ValueError) as e:
        io.err.write("kit autostart: %s\n" % e)
        return 2
    io.out.write("kit autostart: %s: %s\n" % (name, _said(value)))
    record = {"command": "autostart", "project": name, "autostart": value or False}
    if moves:
        record["changes"] = [start._migrated(io, moves)]
    io.log(record)
    return 0


def autostart(io, args):
    if args and args[0] == "list":
        return _list(io, args[1:])
    if args and args[0] in ("on", "off"):
        return _set(io, args[0], args[1:])
    dry = args == ["--dry-run"]
    if args and not dry:
        io.err.write("kit autostart: unknown option %s\n%s" % (args[0], USAGE))
        return 2
    if not io.exists(io.config):
        io.out.write("kit autostart: no config %s; nothing to start\n" % io.config)
        return 0
    try:
        user = config.read(io.config)[0]
    except config.ConfigError as e:
        io.err.write("kit autostart: %s\n" % e)
        if not dry:
            io.log({"command": "autostart", "error": "kit autostart: %s" % e})
        return 2
    names = sorted(n for n, entry in user.get("projects", {}).items() if entry.get("autostart"))
    running = {}
    for sid, name in tmux.sessions(io):
        running.setdefault((name, None), sid)
        running.setdefault((name, _agent(io, sid)), sid)
    record = {"command": "autostart", "started": [], "running": {}, "failed": []}
    for name in names:
        agents = user["projects"][name]["autostart"]
        fresh = agents is not True and len(agents) > 1
        for agent in [None] if agents is True else agents:
            said = name if agent is None else "%s as %s" % (name, agent)
            if (name, agent) in running:
                io.out.write("kit autostart: %s: already running, kit attach %s\n" % (said, running[(name, agent)]))
                record["running"][said] = running[(name, agent)]
                continue
            io.out.write("kit autostart: %s\n" % said)
            keys = ([] if agent is None else ["--agent", agent]) + (["--new"] if fresh else []) + (["--dry-run"] if dry else [])
            rc = start.start(io, [name] + keys, detached=True)
            record["started" if rc == 0 else "failed"].append(said)
            if rc != 0:
                io.err.write("kit autostart: %s: not started (exit code %d)\n" % (said, rc))
    if not names:
        io.out.write("kit autostart: no project has \"autostart\": true or a list of agents in %s\n" % io.config)
    if not dry:
        io.log(record)
    return 1 if record["failed"] else 0
