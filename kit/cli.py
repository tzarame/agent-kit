"""cli.py - the command kit: its words to one command of the sessions or of the set-up, the usage, and the exit codes
(0 done, 1 failed, 2 a wrong command or config)."""
import os
import sys

from kit import machine, plan, tasks
from kit.io import Io, why
from kit.sessions import autostart, chat, mcp, run, start, tmux, wrap

KEYS = """\
  --%s        the model
  --%s    the effort
""" % (" --".join(plan.MODELS), " --".join(plan.EFFORTS))

# the usage and each text of HELP stay within 80 columns: a console wraps a longer line into the next one's place
USAGE = """\
usage: kit COMMAND          more about one: kit help COMMAND

sessions
  kit start PROJECT [KEYS]  start a session of the project and open it
  kit start                 choose one of the sessions started before
  kit list                  the running sessions, then the ended ones
  kit attach ID             open a session
  kit restart ID [KEYS]     start a session anew, or an ended one again;
                            its conversation goes on
  kit restart --all         each running one, when it is idle
  kit kill ID               stop a session
  kit chat ID               a session's conversation, as lines of JSON
  kit say ID "TEXT"         type a message into a session that is idle
  kit autostart             start the projects the config marks "autostart"
  kit autostart on|off ...  mark a project, or no more: kit help autostart

tasks
  kit task COMMAND          the projects' tasks, each given to an agent's
                            session; worked from the first to the last

this machine
  kit setup [OPTIONS]       mend the installation: run it when something
                            the kit needs is missing or broken
  kit update                move the kit to its newest version, and start
                            each session anew when it is idle
  kit centre [--port N]     the control centre: the page of several
                            machines; kept up by kit setup --centre
  kit dashboard [--port N]  the older page of this machine alone
  kit mcp list [PROJECT]    the MCP servers of the config and of Claude
                            Code's own files: kit help mcp
  kit mcp add|take|remove   put one into the config, or take one out

the keys of kit start and kit restart, for that start only
%s  --compact N|default       the size the session compacts at, like 200k
  --agent NAME              the session as this agent: kit help start
  --plugin NAME             one more plugin; the key again for each
  --new                     begin a new conversation
  --dry-run                 print what would be done, and change nothing

the config  ~/.config/agent-kit/config.json
in the kit's folder: docs/config.md (each field of the config) and
docs/context-cost.md (what a call costs, when to set --compact)
""" % KEYS

HELP = {
    "start": """\
kit start PROJECT [KEYS]
kit start
  Starts a session of the project in tmux and opens it on this terminal.
  The session goes on when the terminal is closed: kit attach ID opens it
  again. It continues the agent's last conversation in the project's
  folder; a conversation of another agent, or one a running session is
  in, is left alone and a new one begins.

  With no project: the sessions started before, the running ones and the
  ended ones (kit list), numbered; the number of one opens it, or brings
  it back with its own conversation (kit restart ID). With no terminal:
  the list, and the exit code 2. On the control centre the sessions of
  its hosts too: one of a host is opened there (kit attach ID over ssh
  or Incus), and an ended one brought back there first.

  PROJECT  a project of the config, a folder in the home folder (or in
           AGENT_KIT_ROOT), or owner/name of a GitHub repository (its
           address https://github.com/owner/name too), which
           is cloned when its folder is missing

  The keys hold for this start only and win over the config:
%s  --compact N|default  the conversation is compacted 33k tokens under N
                       (N like 200k or 200000, 100k at least: Claude Code
                       takes no less); default: the config's
  --agent NAME         the session as this agent, in place of the project's:
                       dev, dev-haiku, design, qa, spec, system,
                       toolsmith, trader, tutor, the cards' own cutter,
                       worker-dev, worker-review (cards/run starts them),
                       or one of the machine's own
  --plugin NAME        one more plugin; the key again for each
  --new                begin a new conversation; the earlier ones stay in
                       /resume
  --known              only a project of the config: a folder that is not
                       one, or owner/name, is refused (the control
                       centre's MCP server starts so)
  --dry-run            print the session's config and what the start would
                       do, and change nothing

  In the kit's folder: docs/config.md (each field of the config) and
  docs/context-cost.md (what a call costs, when to set the compaction).
""" % KEYS,
    "list": """\
kit list [--json]
  The kit's running sessions: the ID and the project of each. Then the
  sessions that ended, the newest first: kit restart ID brings one back
  with its own conversation. The 20 newest are kept, each while Claude
  Code keeps its conversation (30 days by default). A tmux session the
  kit did not start is not listed.
  On the control centre (kit setup --centre) the sessions of its hosts
  too, each row with its machine (here for this one); a host not read in
  5 seconds is one line. kit start with no project opens one of them.
  --json  both parts as one JSON object, for a program; this machine's
          sessions only
""",
    "attach": """\
kit attach ID
  Opens a running session on this terminal. Leave it running with tmux's
  detach: Ctrl-b, then d.
""",
    "restart": """\
kit restart ID [KEYS]
kit restart --all
  Starts a running session anew: Claude Code is stopped and started again
  in the same tmux session, so the ID stays, a terminal that has the
  session open keeps it, and its conversation goes on (its own, also
  when other sessions work in the same folder).
  Run it after the config, an agent, a plugin or an MCP server changed:
  a session keeps what it was started with.

  ID         of kit list; or the name of a project that has one session
  KEYS       the keys of kit start, after those the session was started
             with: kit restart ID --opus changes the model, keeps the rest
  --new      begin a new conversation
  --dry-run  print what would be done, and change nothing

  --all      each running session of the kit, when its screen shows it
             idle (the prompt, no work going on); a busy one is waited
             for up to 10 minutes, then named. The session this runs in
             is left, and named. kit update does it last.

  The checks of a start come first: with a wrong config or key the
  session is left running as it is.

  An ended session of kit list is started again the same way, in a new
  tmux session of its ID, with its own conversation; not when that is
  gone, or goes on in a running session (kit attach that one).
""",
    "kill": """\
kit kill ID
  Stops a running session. Its conversation stays: kit list shows it
  among the ended ones, and kit restart ID brings it back.
""",
    "chat": """\
kit chat ID [--after CONVERSATION:N]
  Prints the conversation the session is in, from Claude Code's file of
  it, for the panel's chat: a line of JSON for each message (the owner's
  text, the agent's text, a line for each tool call), the newest 200; and
  last a line with the conversation, the session's state (idle, busy,
  waiting, shell) and the byte the next read starts at. --after reads only
  what came after that byte of that conversation.
  Not shown: the model's thinking, a tool's result, a picture (counted).
""",
    "say": """\
kit say ID "TEXT"
kit say ID -
  Types the text into the session and sends it, as a person would, only
  when the session is idle: no work, no question, nothing typed in its
  prompt. Else it types nothing and exits 75. - reads the text from the
  input. Its lines stay one message. A text that begins with / is a
  command of Claude Code, as if typed there; one that begins with ! (the
  shell mode of Claude Code) is refused.
""",
    "autostart": """\
kit autostart [--dry-run]
  Starts a session of each project that has "autostart": true in the
  config and no session running, and opens none. "autostart": ["dev", "qa"]
  starts one session for each agent named.
  The set-up makes the machine run it when it starts.

kit autostart list [--json]     each project of the config: off, on, or
                                the agents it starts with
kit autostart on PROJECT [AGENT...]
                                mark the project: with no agent, as its
                                own agent; with agents, a session each
kit autostart off PROJECT       no more
""",
    "task": """\
kit task COMMAND
  The projects' tasks, one file each in the kit's data folder. A task is
  given to an agent: a new session of the project, the task its first
  message; it is done when the session's answer ends it. kit task run
  gives the open ones from the first to the last, one session each.

  kit task add PROJECT "GOAL"     a new task
  kit task list PROJECT           the tasks: ID, state, agent, goal
  kit task show|drop PROJECT ID   one task's file; set it dropped
  kit task give PROJECT ID AGENT  give one to an agent
  kit task import PROJECT FILE    a task of each unticked box of the file;
                                  --issues: of each open issue on GitHub
  kit task run PROJECT AGENT      the open ones, the first to the last
  kit task answer PROJECT ID "TEXT"
                                  answer a task that asked

  kit task alone prints each word with its keys.
""",
    "setup": """\
kit setup [OPTIONS]
  Sets this machine up for the kit again: what the installation did, once
  more. Run it when something the kit needs is missing or broken. It
  changes only what is not as it should be, and starts no session.
  In this order: the kit's own update (asked on a terminal), the packages
  git, tmux, curl and python3, the sign-in to GitHub, Claude Code when it
  is missing, the kit's files (the command kit, the PATH line of
  ~/.bashrc, the autostart).

  kit setup --help     its keys
  kit setup --dry-run  say what it would do, and change nothing
  kit setup --centre   this machine is the control centre: kit list and
                       kit start show the sessions of its hosts too
  kit setup --remove   take the installation away: the kit's sessions
                       stopped, then the command kit, the PATH line and
                       the autostart. The config, the sign-ins, the
                       conversations, the packages and Claude Code stay.
""",
    "update": """\
kit update [--no-restart]
  Moves the kit's copy to its newest version (the branch main for a copy
  on main, else the latest release), sets the machine up again (installed:
  as kit setup; without installation: what a start needs), and then
  starts each running session anew when it is idle (kit restart --all),
  so it runs the new code. It asks nothing.
  --no-restart  the sessions keep the old code until kit restart, and a running
                control centre until systemctl --user restart kit-centre
  The last line says what happened. Exit code: 0 at the newest; 1 the
  copy was not moved; 2 a wrong key; 3 it moved, and the set-up left
  work not done (the sessions are not started anew then), or the command
  kit is of another copy, which is named and left as it is.
""",
    "dashboard": """\
kit dashboard [--port N]
  Runs the web page of this machine alone until Ctrl-C: the projects,
  the sessions, a console, the files. It is the older page and gets
  nothing new: the page of several machines, with the tasks and the
  hosts, is the control centre, kit centre.
  It listens on the machine's Tailscale address, else on 127.0.0.1. The
  port: --port N, else the variable AGENT_KIT_DASH_PORT, else PORT of
  dashboard.env, else 8765.
""",
    "centre": """\
kit centre [--port N] [--bind ADDR]
kit centre mcp-key add NAME LEVEL [PROJECT...] | list | remove NAME | system
  Runs the control centre until Ctrl-C: one page for this machine and
  the hosts added to it, with their projects, sessions and tasks. It
  listens on the machine's Tailscale address, else on 127.0.0.1, and
  prints the page's address. The port: --port N, else the variable
  AGENT_KIT_CENTRE_PORT, else 8766.
  To keep it up from the machine's start, with no terminal: kit setup
  --centre installs it as a service of the user, and kit update starts
  it anew; kit setup --no-centre takes it off.
  mcp-key  the keys of the centre's MCP server (docs/mcp.md)
""",
    "mcp": """\
kit mcp list [PROJECT [--agent NAME]]
kit mcp add NAME LAYER [--file FILE] [--replace]
kit mcp take NAME user LAYER
kit mcp remove NAME LAYER
kit mcp remove NAME user | kit mcp remove NAME local|project FOLDER
  A session's MCP servers belong in the kit's config: the field
  mcp_servers of a layer. LAYER is --session (the machine's), --agent
  NAME or --project NAME. The servers of the layers add up, joined by
  name; a session gets a change at its next start (docs/config.md).
  add      a server into a layer: its object, as the value of one name in
           .mcp.json, from FILE or the standard input, never from a word
  take     a server of Claude Code's user scope into a layer, then
           claude mcp remove takes it out of the user scope
  remove   a server out of a layer; with a scope, one of Claude Code's
           files, by Claude Code's own command
  list     the config's servers and their layers, then those of Claude
           Code's files; with PROJECT, the servers a session of it holds
  After a change the running sessions that would differ are named, with
  kit restart ID; none is restarted. No value of a server is printed.

  A session without mcp_strict also gets the servers added to Claude
  Code's own files (claude mcp add); with project_config false, not those
  of a .mcp.json of its folder or a folder above it.
""",
    "help": """\
kit help [COMMAND]
  The list of the commands, or more about one of them.
""",
}


def setup(io, args):
    """install/setup.sh --no-start in place of the kit; with --remove, the parts of installation taken away"""
    if "--remove" in args:
        return machine.remove(io, args, tmux.sessions)
    try:
        io.exec(["bash", os.path.join(io.kit, "install", "setup.sh"), "--no-start"] + list(args), io.environ)
    except OSError as e:
        io.err.write("kit setup: %s\n" % why(e))
    return 1


def update(io, args):
    """install/update.sh in place of the kit: the copy moved on, the set-up by the mode, the sessions started anew
    when idle unless --no-restart, one last line"""
    if args not in ([], ["--no-restart"]):
        io.err.write("kit update takes only --no-restart\n")
        return 2
    try:
        io.exec(["bash", os.path.join(io.kit, "install", "update.sh")] + args, io.environ)
    except OSError as e:
        io.err.write("kit update: %s\n" % why(e))
    return 1


def centre(io, args):
    """the control centre's own program in place of the kit, on the machine's Tailscale address unless --bind says
    another; its mcp-key commands pass as they are (centre-run, decision 1)"""
    words = list(args) if args[:1] == ["mcp-key"] or "--bind" in args else ["--bind", "tailscale"] + list(args)
    try:
        io.exec([sys.executable, "-I", os.path.join(io.kit, "centre", "centre.py")] + words, io.environ)
    except OSError as e:
        io.err.write("kit centre: %s\n" % why(e))
    return 1


def dashboard(io, args):
    """the dashboard's own program in place of the kit: the core runs it and imports nothing of it"""
    try:
        io.exec([sys.executable, "-I", os.path.join(io.kit, "dashboard", "dash.py"), "--bind", "tailscale"]
                + list(args), io.environ)
    except OSError as e:
        io.err.write("kit dashboard: %s\n" % why(e))
    return 1


# run, setup-files and setup-log are for tmux and install/setup.sh, and wrap for a program that starts Claude Code
# itself (Paseo); they are not in the usage
COMMANDS = {"start": start.start, "list": tmux.list_sessions, "attach": tmux.attach, "kill": tmux.kill, "run": run.run,
            "restart": start.restart, "chat": chat.chat, "say": chat.say, "autostart": autostart.autostart, "mcp": mcp.mcp, "setup": setup, "update": update, "dashboard": dashboard, "centre": centre, "task": tasks.task, "setup-files": machine.setup_files,
            "setup-log": machine.setup_log, "wrap": wrap.wrap}
PARKED = {"killall": "kit killall is parked; stop each session: kit kill ID",
          "new": "kit new is now kit start: kit start PROJECT [KEYS]"}


def main(argv, io=None):
    io = io or Io()
    cmd, args = (argv[0], argv[1:]) if argv else ("help", [])
    if cmd in ("help", "-h", "--help"):
        if args[:1] and args[0] not in HELP:
            io.err.write("kit help: no command %s\n%s" % (args[0], USAGE))
            return 2
        io.out.write(HELP[args[0]] if args else USAGE)
        return 0
    if cmd in COMMANDS:
        return COMMANDS[cmd](io, args)
    if cmd in PARKED:
        io.err.write(PARKED[cmd] + "\n")
    else:
        io.err.write("kit: unknown command %s\n%s" % (cmd, USAGE))
    return 2
