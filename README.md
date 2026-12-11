# agent-kit

agent-kit sets up a Linux machine (Debian, Ubuntu, Arch or CachyOS, Fedora) for work with Claude Code and starts
Claude there in tmux, with our plugins and settings. Each session can be reached from the Claude app with Remote
Control.

## Install

The kit is a clone of `https://github.com/tzarame/agent-kit`. It runs in two modes, with the same commands, the
same config (`~/.config/agent-kit/`) and the same sessions: a session started in one mode is listed, opened and
stopped in the other.

| | Without installation | Installed |
|---|---|---|
| Get it | `git clone https://github.com/tzarame/agent-kit ~/agent-kit` (any folder) | the same, then `~/agent-kit/bin/kit setup` |
| Start a project | `~/agent-kit/bin/kit start PROJECT` | `kit start PROJECT` |
| The first start | makes the machine ready as your user: the packages it can get without root, Claude Code, the Claude sign-in on a terminal, Claude Code's first-run keys | the same was done by `kit setup` |
| Update | `~/agent-kit/bin/kit update` | `kit update` |
| Adds | nothing: no command on the `PATH`, no line in `~/.bashrc`, no unit; nothing runs when you do not start it, and nothing at boot | `~/.local/bin/kit` (a link to the clone's `bin/kit`), the line of `~/.bashrc` that puts `~/.local/bin` on the `PATH`, the start at boot (`kit-autostart`) |
| Take it away | delete the clone | `kit setup --remove`: stops the sessions, each named (their conversations are kept), then takes away those three |

Run it as your normal user, not as root. A later start finds the machine ready and changes nothing more.

`kit update` is one command in both modes, and asks nothing. It moves the clone to its newest version (the branch
`main` for a clone on `main`, else the latest release), then runs the new version's own steps: the set-up again
(installed: as `kit setup`; without installation: what a start needs, and nothing more), then each running session
of the kit started anew when its screen shows it idle (`kit restart --all`), so it runs the new code and its
conversation goes on. A session still busy after 10 minutes is named, with the command that does it later; so is
the session the update runs in. `kit update --no-restart` leaves the sessions as they are. The last line names the
version before and after, and `kit.log` has it too. A clone moved by `git pull` by hand is fine too: the next start
uses the new code, and a running session keeps the code it started with until `kit restart`.

**GitHub.** The sign-in is asked only when a start must clone a project (`kit start owner/name` with no folder): on a
terminal `gh auth login` asks it; with none the start says how and exits 1. Two ways: your own login
(`gh auth login`), or the agents' GitHub App: `kit setup --app-client-id ID`, the App's Client ID, which is not a
secret.

**The trust question.** Claude Code asks whether to trust a folder it has not opened. Each start marks the
project's folder trusted in `~/.claude.json`, so a session does not wait on the question. A session nobody opens
(`kit autostart`, a start with no terminal) that still shows a question is said, with `kit attach ID` to answer it.

**Root.** Only two steps may need it; the kit never asks for a password and uses sudo only when it needs none.

| Step | Without root | When that fails |
|---|---|---|
| The packages git, tmux, curl, python3 | Debian, Ubuntu: into the home folder | the command for root is said (`apt-get`, `dnf` or `pacman`), and the start or the set-up stops with exit 1 |
| The start at boot (installed only) | `loginctl enable-linger` as your user | the command for root is said: `loginctl enable-linger USER` |

## Daily use

| You want to | Run |
|---|---|
| Mend the installation, when something the kit needs is missing or broken: it does once more what the installation did, changes only what is not as it should be, and starts no session | `kit setup` |
| Update the kit, with no question asked; the sessions are started anew when idle | `kit update`, or `kit update --no-restart` |
| Start a session of a project | `kit start PROJECT` |
| See what a start would do, with no change | `kit start PROJECT --dry-run`, or `kit setup --dry-run` |
| See the sessions: the running ones, then those that ended | `kit list` |
| Bring an ended session back, with its own conversation | `kit restart ID`, with an ID of the ended ones of `kit list`; or `kit start` with no project, and the number of one |
| Make this machine the control centre: its page is kept up as a service of the user, from the machine's start (no root), and `kit list` and `kit start` with no project show the sessions of the centre's hosts too, and open one there or bring it back there. `kit setup --no-centre` takes it off and keeps the centre's hosts and keys | `kit setup --centre` |
| Open a session, or stop it | `kit attach ID`, `kit kill ID` |
| Start a session anew, after the config, an agent, a plugin or an MCP server changed, or after an update: the ID, the terminal that has it open and the conversation stay | `kit restart ID`; with keys, as `kit restart ID --opus`, they come after those it was started with |
| Put an MCP server into the config, move one in from Claude Code's files, or see a project's | `kit mcp add NAME --project PROJECT --file FILE`, `kit mcp take NAME user --agent AGENT`, `kit mcp list PROJECT` |
| Start a session anew, after the config, an agent, a plugin or an MCP server changed, or after an update: the ID, the terminal that has it open and the conversation stay | `kit restart ID`; with keys, as `kit restart ID --opus`, they come after those it was started with; `kit restart --all`: each one, when it is idle |
| Read a session's conversation, or send it a message without opening it: the message is typed only when the session is idle, else nothing is typed (exit 75), and its output says "its turn began" once the session took it; the control centre's chat and its MCP server use both | `kit chat ID` (lines of JSON), `kit say ID "TEXT"`, or `kit say ID -` to read the text from the input |
| Read about a command | `kit help`, `kit help COMMAND` |
| Start each project with `"autostart": true` (or a list of agents, a session each) that has no session running | `kit autostart` |
| Say which projects start with the machine; mark one (with its agents) or no more | `kit autostart list`, `kit autostart on PROJECT [AGENT...]`, `kit autostart off PROJECT` |
| Take installation away | `kit setup --remove` |

Without installation each of these is `CLONE/bin/kit` in place of `kit`.

`PROJECT` is a project of the config, a folder in your home folder (or in `AGENT_KIT_ROOT`), or `owner/name` of a
GitHub repository: `kit start` clones it when its folder is missing. A project of the config with no `folder` is
`ROOT/NAME`.

Each `kit start` is a new tmux session with a random ID, so several sessions of one project can run side by side.
A session continues its agent's last conversation in its folder, and begins a new one when the folder's last is another agent's or a running session is in it; `kit start PROJECT --new` begins a new one, and so does
`/clear` in the session. The session goes on after the terminal or the ssh connection is closed: `kit attach ID`
opens it again.

Claude Code is installed when it is missing and updates itself. The set-up's log marks each step `✓` (done), `✗`
(not done) or `-` (skipped) and ends with what was not done. `kit setup --help` lists the keys.

A project is one repository: two entries of the config cannot name the same `repo`. Each session of a project has
Remote Control, and its name begins with the project's, so the list on the phone groups by project.

## Tasks

A task is one Markdown file, `~/.local/share/agent-kit/tasks/PROJECT/ID.md`: a header with its state, its agent and
where it is kept, then the goal and what the session answered. What is asked may be kept elsewhere (a spec's task,
an issue on GitHub, a file): the task names that place, and the agent reads it there and marks it done there.

| You want to | Run |
|---|---|
| Add a task, or take the tasks of a list | `kit task add PROJECT "GOAL" [--from SOURCE]`; `kit task import PROJECT FILE` (each unticked box), `kit task import PROJECT --issues [OWNER/NAME] [--label LABEL]` (each open issue) |
| See the tasks, or one | `kit task list PROJECT`, `kit task show PROJECT ID` |
| Give one task to an agent | `kit task give PROJECT ID AGENT` |
| Work the open tasks from the first to the last | `kit task run PROJECT AGENT`; `kit task run PROJECT --off` stops after the one given now |
| Answer a task that asked | `kit task answer PROJECT ID "TEXT"` |
| Drop a task | `kit task drop PROJECT ID` (its file is kept) |

A given task is a new session of the project, the task its first message; nobody needs to watch it. Its answer ends
with a line that says how it ended: done, asked (it waits for your answer, and tells you on the phone when Remote
Control is connected) or failed. A session that stops with no such line is told to go on, a few times. In a run, a
task that asked does not hold the others: the next one is given, and your answer later goes on in the conversation
that asked. A public repository's issues are taken only with `--label`, since anyone can open one there.

Only Claude Code takes a task for now: a project of another engine is refused by name.

## The keys of a start

They hold for that session only, are not written to the config, and win over the config and the agent.
`kit restart ID` gives a session the keys of its start again, but for `--new`, and goes on with the conversation the
session is in, also when other sessions work in the same folder.

| Key | Meaning |
|---|---|
| `--opus`, `--sonnet`, `--haiku`, `--fable` | The session's model. |
| `--low`, `--medium`, `--high`, `--xhigh`, `--max` | The session's effort. |
| `--compact N` | The size the session compacts at, for example `200k`, and `100k` at least: the conversation is compacted 33 thousand tokens under it. It is in place of the config's `compact_window`; `default` takes the config's. |
| `--agent NAME` | The session as the agent `NAME` (`dev`, `dev-eco`, `dev-haiku`, `design`, `qa`, `spec`, `system`, `toolsmith`, `trader`, `tutor`, or one of yours), in place of the project's `agent`. |
| `--plugin NAME` | One more plugin for the session; the key again for each. |
| `--new` | Begin a new conversation, in place of the last one of the folder. The earlier ones stay in `/resume`. |
| `--dry-run` | Print the session's config, its environment and its command line, and change nothing. A variable's value is printed only for the kit's list of harmless names (`plan.PLAIN_VARS`), any other as its fingerprint; a value is in the config file, and after a start in `sessions/ID.json`. |

Example: `kit start my-site --agent design --sonnet --high`

## The config

`~/.config/agent-kit/config.json` holds what each session gets. The first run copies the kit's defaults there
(`kit/defaults.json`); then the file is yours, and a field you leave out takes its default. Its groups:

- `session`: the fields of every session, such as `model`, `effort`, `subagent_model`, `compact_window`,
  `remote_control`, `plugins` and `env`. By default the kit sets none of the model, the effort, the window, the
  agent, the tools or the system prompt: the session has Claude Code's own.
- `agents`: an agent is one description by its name: any of the session's fields, with its role (`role`, a
  Markdown file) and its plugins, such as `{"work": {"agent": "dev", "model": "opus", "system_prompt":
  "~/prompts/work.md"}}`; `agent` inside it is the agent it is built over. The kit has `dev`, `design`, `qa` and
  `spec` (`content/agents/NAME.json`). A project's field `agent` or `--agent NAME` takes one; the order is the defaults,
  `session`, the project, the agent, then the start's keys, and the plugins add up.
- `projects`: one entry for each project, with its `repo`, `folder` and `autostart`, and any session field that the
  project changes. `kit start` adds the entry of a new project. The old kit called it a profile, one file each;
  its old file is read once into the entry and kept.
- `user`: what the set-up writes into Claude Code's own `~/.claude/settings.json`, for every session of the user.

`version` says which of the kit's changes the file has had. When a release changes a field the file holds, the next
set-up or start brings the file up to date, keeps a value you wrote, and keeps the file as it was as
`config.json.vN`.

Each field, its default and how it reaches Claude Code: [docs/config.md](docs/config.md).

## Agents, skills and plugins

Each text has one place:

- An **agent** is the session's role: `dev`, `design`, `qa` or `spec` (the field `agent`, or `--agent NAME`);
  none by default. Its text is added to the system prompt.
- A **skill** is knowledge for one kind of work. It is loaded by a call of Skill, and is never in the prompt.
- A **plugin** is packaging only: a folder with an agent, its skills and its hooks. Each session has `agent-kit`
  (the kit's rules, the security skill, the gate of a command for the owner), the agent's plugin, and those of the
  field `plugins`.
- The **system prompt** is Claude Code's own by default. A profile's `system_prompt` names a Markdown file
  given in its place, then the agent's text; `system_prompt_append` names one added to it. The kit's rules are
  such a file: `content/plugins/agent-kit/system-prompt.md`. `kit start PROJECT --dry-run` prints the prompt, or
  the role's agent the session is started as, whose file holds it.
  A plugin of the session adds its own lines: the `system-prompt.md` (the session and its subagents) and the
  `agent.md` (the session) in its folder, as `content/plugins/openspec` does.

OpenSpec is the plugin `openspec`: `"plugins": ["openspec"]` in a project's entry, or `--plugin openspec` for one
start. It brings the program and its skills; the session makes the project's `openspec/` folder with
`openspec init`.

What each plugin holds: [content/plugins/README.md](content/plugins/README.md).

### What a session of the kit's agents has

The kit's agents (`dev`, `design`, `qa`, `spec`, `toolsmith`, `tutor`) start with the kit's own system prompt in place of
Claude Code's, a short list of tools, the web tools for the subagents only (ask the subagent `web`), and a window
of 256 thousand tokens (133 thousand on haiku): the session compacts 33 thousand under it, and `/autocompact` moves
it in the session. `trader` is `dev` with the rules of trading (no real order, no key that can trade, without the owner's word). `dev-haiku` is `dev` as it is, on haiku with a window of 132 thousand. `dev-eco` is `dev` at the least cost: on haiku, a window of 133
thousand, and only `Bash`, `Read`, `Edit`, `Write`, `Skill`, `Agent`, `ToolSearch` and `SubscribePR`. Each is a field of the agent's file in `content/agents/`: `system_prompt`, `tools`,
`subagent_tools`, `compact_window`; a project or an agent of yours sets its own over them.

A session of a role is started as the agent of the role's plugin (`--agent design:design`): the file
`content/plugins/ROLE/agents/ROLE.md` holds the session's prompt and takes the subagents' tools away. `content/build`
writes it from the texts above; the description names it in `plugin_agent`. When the session's texts or tools are
not those of the file (`trader`, a role text or a plugin of yours), the session is started as before, with its prompt
on the command line, and `kit start PROJECT --dry-run` says why. The same role works in a plain `claude`, with no kit:
[content/plugins/README.md](content/plugins/README.md#the-roles-as-agents).

`system` is the owner's session for the whole system: its tools are the control centre's MCP server alone, at
the owner's level, and each change there asks him first, on his phone by Remote Control. It runs in the kit's
folder; its key and its project are set as [docs/mcp.md](docs/mcp.md) says.

Each of the kit's agents names `SubscribePR`, Claude Code's tool that follows a pull request's events (reviews,
checks, comments). In Claude Code 2.1.332 it does not come into a session of the kit even when named (measured
2026-11-29); it is named so that it comes in when Claude Code gives it.

### A tool of another developer

By default the kit does not limit a session's MCP servers or tools. A profile can: `tools` lists the built-in
tools, `mcp_servers` gives servers as in `.mcp.json` (the machine's, the project's and the agent's add up, joined by
the server's name) and `mcp_strict` makes them the only ones, `bundled_skills`
false or `bundled_skills_off` turns off Claude Code's bundled skills, `builtin_plugins_off` its built-in plugins
and `subagents_off` subagents by name, and `project_config` false leaves out what the
project's repository holds for Claude Code (its `.claude/` and `.mcp.json`; its `CLAUDE.md` is still read).
`kit mcp` writes the servers into the config, with no edit of JSON by hand: `kit mcp add NAME LAYER --file FILE`
puts one into a layer (`--session`, `--agent NAME` or `--project NAME`), its object read from the file or the
standard input, never from a word of the command; `kit mcp take NAME user LAYER` moves one of Claude Code's user
scope (`claude mcp add`) into a layer; `kit mcp remove NAME LAYER` takes one out. After a change it names the
running sessions that would differ, with `kit restart ID`. `kit mcp list` names the servers of the config and of
Claude Code's own files, `kit mcp list PROJECT` those a session of the project holds, and `kit start PROJECT
--dry-run` names those of Claude Code's files. No value of a server is printed, and the log has fingerprints.
`kit mcp remove NAME SCOPE` removes one of Claude Code's files by its own command. A tool of another developer is
connected in Claude Code's own ways:

- **A plugin**: put its folder (the one with `.claude-plugin/plugin.json`) in `~/.local/share/agent-kit/plugins/`,
  and name it in the field `plugins` or by `--plugin NAME`. Its skills, its MCP servers (`.mcp.json` of the plugin)
  and the programs in its `bin/` come into the session.
- **An MCP server of a project**: the project's own `.mcp.json`. Claude Code asks once whether to use it.
- **A program with its own installer**: install it as its developer says; the session finds it on the `PATH`.

A tool's installer and its servers run with your rights: read what you install.

The plugins also work without the kit: add this repository as a marketplace in Claude Code
(`claude plugin marketplace add`) and install them from it.

## Where the kit keeps its files

Nothing is written into a project's folder.

| Place | Content |
|---|---|
| The clone | This repository, in any folder; `~/.agent-kit` on the machines set up before. |
| `~/.local/bin/kit` | Installed only: the command, a link to the clone's `bin/kit`. |
| `~/.config/agent-kit/config.json` | The config; `config.json.vN`, the config as it was before a release changed it. |
| `~/.config/agent-kit/sessions/ID.json` | The config of one session, as it was started. `kit kill ID` removes it, and `kit list` that of a session gone. |
| `~/.config/agent-kit/sessions/ID.mcp.json` | The MCP servers of one session's profile, readable by you only. `kit kill ID` removes it. |
| `~/.config/agent-kit/sessions/ID.conversation` | The conversation one session is in now, written by the kit's plugin when the session starts, resumes, clears and compacts. |
| `~/.config/agent-kit/past/ID.json` | A session that ended, so `kit restart ID` can bring it back: its project, folder, agent, the keys of its start, its conversation, when it ended and its first words. The 20 newest, each while Claude Code keeps its conversation. |
| `~/.local/share/agent-kit/tasks/PROJECT/ID.md` | One task: its state, its agent, its source, the goal and the answers. |
| `~/.config/agent-kit/centre/` | The control centre's own: its key, its hosts and the keys and certificates it reaches them with, the MCP server's keys (their hashes) and the system agent's key. |
| `~/.config/agent-kit/kit.log` | One line for each start, kill and set-up of the kit's files, with each change whole. A variable's value is there only for the kit's list of harmless names, any other value of a variable, and a key or a token anywhere, only as its fingerprint. |
| `~/.claude.json`, `~/.claude/settings.json`, `~/.bashrc` | A few keys of Claude Code and the line that puts `~/.local/bin` on the `PATH`; the other keys and lines are kept. |

Read `kit.log` first when a session did not get what you expected.

## Good to know

- Claude Code needs about 1.2 GB free in the home folder to install; with less the set-up says so and does not start
  the installer.
- The start at boot: `kit setup` writes your own unit `~/.local/share/systemd/user/kit-autostart.service`, which
  runs `kit autostart`. It runs at boot only when your user has linger (see Root above). The kit has no script that
  root runs.
- With the key of the agents' GitHub App on the machine (`install/gh-app.sh key`), the sessions work on GitHub as the
  App, not as the person who signed in.
- The dashboard: `kit dashboard` runs a page of the projects and their sessions (start, stop, a console, the
  files) until Ctrl-C, on the machine's Tailscale address when it has one, else on 127.0.0.1, port 8765. From
  another device of the same Tailscale user it opens with no key; anyone else needs the key
  (`python3 dashboard/dash.py key`). It is a program beside the kit: a session runs the same with it off. It is
  frozen: it is mended, and it gets nothing new ("Two products" below).
- The control centre: `kit setup --centre` installs it (the user's unit `kit-centre.service` runs it from the
  machine's start, and `kit update` starts it anew with the new code), and `kit centre [--bind ADDR] [--port N]`
  runs it by hand (the machine's Tailscale address, else 127.0.0.1; port 8766). It is not `kit dashboard`, the
  page of one machine. It is one page for several machines. Projects lists the projects of every host with their sessions and tasks; a task
  is shown, given and dropped there, and a question of one answered. Hosts adds a machine over ssh (a port and a
  jump host too), with the centre's own key, or an Incus, and installs the kit there; an agent is started and
  stopped on a host or in a machine of an Incus. It reaches a host's kit on this machine or over ssh, and lets a
  visitor in as the dashboard does. Removing a host takes it off the list; the centre deletes no machine. Its MCP
  server at `/mcp` lets an agent do the same with a key of its own, of the level `read` or `manage`
  ([docs/mcp.md](docs/mcp.md)).
- Waiting outside the kit for now: the editor (code-server, VS Code), the telemetry, the set-up of Tailscale and
  the dev copy. The telemetry and the sessions' isolation are planned; neither is built yet.

## This repository

| Folder | Content |
|---|---|
| [install](install/) | `setup.sh`, the set-up of the machine in bash: the packages, the sign-ins, the GitHub App. |
| [kit](kit/) | The command `kit` in Python: the config, the session's plan, the start in tmux, the kit's files. |
| [content](content/) | What a session is made of: the agents (`agents/`) and our Claude Code plugins (`plugins/`). |
| [dashboard](dashboard/), [centre](centre/) | The page of one machine's sessions, and the page of several machines. |
| [tests](tests/) | The tests: `python3 -m unittest discover -s tests`; of the dashboard and the centre: `bash tests/NAME.test.sh`. |
| [docs](docs/) | The references: the fields of the config, the cost of the context. |

### Two products, and the parts of the orchestrator

The repository holds two products, released together:

- **The agents**, `content/`: Claude Code's plugins, the roles as their agents (`design:design`) and the
  marketplace at the root. A plain `claude` takes them with no kit
  ([content/plugins/README.md](content/plugins/README.md#the-roles-as-agents)); nothing of `kit/` runs in such a
  session. One tool crosses the line: `content/build` imports `kit` to write the roles' agent files.
- **The orchestrator**, `kit/`, `install/`, `centre/`: it makes machines ready, and starts and keeps sessions on
  them.

| Part | Its one job | Its contract with its neighbour |
|---|---|---|
| The launcher (`kit start`, `list`, `attach`, `kill`, `autostart`) | a config into one session | `config.json`; the output of `kit start --dry-run` |
| The tasks (in pull request #306, not yet here) | the store of tasks, and which one is next | a task's file; the list of tasks as JSON |
| The centre (`centre/`) | the machines and what runs on them, on one page | `kit` run on the machine over ssh, or in a machine of Incus |
| The set-up (`install/`, `kit setup`, `kit update`) | a machine made ready and kept new | the commands' exit codes and last line |

The centre's contract with a machine is the kit's own commands run there (the owner's choice, 2026-12-06). Today it
still reads a machine through that machine's dashboard over HTTP, and adds one over ssh with the dashboard's
`dash.py key`; pull request #306 brings the first commands run over ssh. The dashboard of one machine
(`dashboard/`) is frozen: it is mended, and it gets nothing new.

This repository is the version to install: the kit is developed elsewhere and comes here as a release.
