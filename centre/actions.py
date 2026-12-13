"""actions.py - the panel's list of actions (control-panel, decision 8): each command of kit/cli.py with its place
on the screen, or why it has none, and the same for each word of `kit task`. tests/test_panel_actions.py keeps the
list equal to the kit's commands, each route a route of the centre, and each route asked by the page. Only data:
it imports nothing and nothing of the centre reads it."""

# a command the screen does: the routes under /api/v1 that run it on a host (HOST, MACHINE and ID stand for a name),
# and the words of centre/page.html that ask each (all of them are in the page)
CHAT = ("GET", "/hosts/HOST/agents/ID/chat",
        ('call(null, "GET", agentsPath(c.host, c.machine, "/" + encodeURIComponent(c.id) + "/chat" + after))',))
SAY = ("POST", "/hosts/HOST/agents/ID/say",
       ('call(null, "POST", agentsPath(c.host, c.machine, "/" + encodeURIComponent(c.id) + "/say"), { text })',))
READ = ('[agentsPath, tasksPath].map((path) =>', 'call(null, "GET", path(host, machine))')   # the two lists of a host
ON_SCREEN = {
    "start": [("POST", "/hosts/HOST/agents", ('call(null, "POST", agentsPath(',))],
    "list": [("GET", "/hosts/HOST/agents", READ)],
    "kill": [("DELETE", "/hosts/HOST/agents/ID", ('call(null, "DELETE", agentsPath(',))],
    "restart": [("POST", "/hosts/HOST/agents/ID/restart",
                 ('call(null, "POST", agentsPath(host, machine, "/" + encodeURIComponent(x.id) + "/restart"))',))],
    "chat": [CHAT],
    "say": [SAY],
    "attach": [CHAT, SAY],   # the chat is the screen's way into a session, as kit attach is a terminal's
    "setup": [("POST", "/hosts/HOST/kit", ('call(null, "POST", hostPath(host, "/kit"))',))],
    "task": [("GET", "/hosts/HOST/tasks", READ),
             ("POST", "/hosts/HOST/tasks", ('call(null, "POST", tasksPath(',))],
    # which projects start with the machine: read, one set (on with agents, on, off), those marked started now
    "autostart": [("GET", "/hosts/HOST/autostart", ('call(null, "GET", autostartPath(host, machine))',)),
                  ("POST", "/hosts/HOST/autostart", ('autostartDo(host, machine, "", { project: p, autostart: value }',)),
                  ("POST", "/hosts/HOST/autostart/run", ('autostartDo(host, machine, "/run", undefined',))],
}
# a command with no place on the screen yet, and the task of the change control-panel that brings it. A new command
# is not added here: it gets its place (the test holds this list to those of the day it was made)
NOT_YET = {
    "mcp": "4.14, after #311: kit mcp gets the servers of the kit's config there, and its words are set then",
    "update": "5.3: the change kit-update; the route of setup puts the centre's own copy on a host",
}
# a command that is no action of a person at the screen, and why
NOT_AN_ACTION = {
    "dashboard": "it runs the panel of one machine",
    "centre": "it runs the centre itself",
    "run": "tmux runs it inside a session",
    "setup-files": "the set-up runs it",
    "setup-log": "the set-up runs it",
    "wrap": "a program that starts Claude Code itself runs it",
}

# the words of `kit task`: the route of each on the screen (PROJECT and TASK stand for a project and a task's
# number) with the words of the page that ask it, and those with none yet
TASK_ON_SCREEN = {
    "list": ("GET", "/hosts/HOST/tasks", READ),
    "add": ("POST", "/hosts/HOST/tasks", ('taskDo(host, machine, "", {',)),
    "answer": ("POST", "/hosts/HOST/tasks/answer", ('taskDo(host, machine, "/answer", {',)),
    "run": ("POST", "/hosts/HOST/tasks/run", ('taskDo(host, machine, "/run", {',)),
    "import": ("POST", "/hosts/HOST/tasks/issues",   # and /boxes, for a file's boxes
               ('taskDo(host, machine, "/issues", {', 'taskDo(host, machine, "/boxes", {')),
    "show": ("GET", "/hosts/HOST/tasks/PROJECT/TASK",
             ('call(null, "GET", tasksPath(host, machine, "/" + encodeURIComponent(project) + "/" + id))',)),
    "give": ("POST", "/hosts/HOST/tasks/give", ('taskDo(host, machine, "/give", {',)),
    "drop": ("POST", "/hosts/HOST/tasks/drop", ('taskDo(host, machine, "/drop", {',)),
}
TASK_NOT_YET = {}   # each word has its place; a new word of `kit task` gets one too (the test lets none wait)


def unlisted(commands, *lists):
    """(the commands that are on none of the lists, the names of the lists that are no command), each sorted"""
    named = [n for one in lists for n in one]
    return sorted(set(commands) - set(named)), sorted(set(named) - set(commands))
