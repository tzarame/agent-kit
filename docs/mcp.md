# The control centre's MCP server

The control centre (`python3 centre/centre.py`) serves an MCP server at `/mcp` on its own address. Through it an
agent reads and manages the kit's sessions and tasks on every host the centre reaches, as the centre's page does:
each tool runs the kit's own command on the host (`kit list`, `kit chat`, `kit say`, `kit start`, `kit kill`,
`kit restart`, `kit task ...`), over SSH or in a machine of Incus. With the centre off there is no server, and the
sessions run the same. The decisions are in `openspec/changes/panel-orchestrator/design.md` (R1 to R11).

## A key

Each client has a key of its own. The centre keeps its SHA-256 only and prints the key once:

```
python3 centre/centre.py mcp-key add NAME LEVEL [PROJECT...]   # prints the key
python3 centre/centre.py mcp-key list                          # names, levels, projects; never a key
python3 centre/centre.py mcp-key remove NAME                   # refused from the next call on
python3 centre/centre.py mcp-key system                        # the system agent's key, into its file, not shown
```

- `LEVEL` is `read` or `manage`. A message typed into a session steers it as the owner's own words do, so a
  message is `manage`, as a start, a stop, a restart and a task are.
- `PROJECT`: the key is for these projects only, by their names in the hosts' config (as `kit list` shows them);
  none: all. A limited key sees the sessions and tasks of its projects only, and acts on nothing else.
- The keys are in `~/.config/agent-kit/centre/mcp-keys.json` (mode 600). The centre's own key (the page's, in
  `key` there) is no key of the MCP server.

## A session of the kit with the server

In the config, the field `mcp_servers` of a project, an agent or `session` (`docs/config.md`):

```json
"mcp_servers": {
  "kit": {
    "type": "http",
    "url": "http://127.0.0.1:8766/mcp",
    "headers": {"Authorization": "Bearer KEY", "X-Agent-Kit-Session": "${AGENT_KIT_SESSION}"}
  }
}
```

- The URL is the centre's address as the session's machine reaches it: 127.0.0.1 on the centre's machine, its
  Tailscale address elsewhere (the centre listens there with `--bind`).
- `X-Agent-Kit-Session` names the session: the server refuses it a `say`, a `stop` or a `restart` of a session
  with its own ID, on any host (the header names no host). `start` and the `task_*` tools are outside the guard:
  they act on a project and its tasks. It is a guard against a mistake, not a wall: the bounds are the key's level
  and projects. An empty value is no header;
  a value that is not a session's ID refuses those three tools for every session. Outside a session of the kit
  the variable is not set, and Claude Code sends the text `${AGENT_KIT_SESSION}` as it is: leave the header out
  there.
- Claude Code loads the server's tools on demand: at a session's start they cost about 0.2k tokens.
- The key is in the session's MCP file (`sessions/ID.mcp.json`, mode 600), which the sessions of the same user can
  read: give a session the key of the level and projects it may have.

## The system agent

The agent `system` (`content/agents/system.{json,md}`) is the owner's session for the whole system: its tools are
this server alone, at the level `manage` for all projects, and `AskUserQuestion`; no shell, no file, no web.

1. `python3 centre/centre.py mcp-key system` on the centre's machine makes the key `system` and writes it to
   `~/.config/agent-kit/centre/system-headers.json` (mode 600) as `{"Authorization": "Bearer KEY"}`; it prints no
   key. Run again, it makes a new key and takes back the one before in the same write; `mcp-key remove system`
   takes it back and removes the file.
2. A project for it in the config, in the kit's folder (`~/.agent-kit`, or where the kit was cloned):
   `"projects": {"agent-kit": {"folder": "~/.agent-kit", "agent": "system", "autostart": true}}`.
3. `kit start agent-kit`, the start of the dashboard or of the centre's page, and `kit autostart` when the machine
   starts: each starts it with Remote Control, continuing its last conversation.

- The key is in no file of the kit: the server's `headersHelper` is `cat` of that file, which Claude Code runs at
  each connection. `sessions/ID.json`, `sessions/ID.mcp.json` and `kit start --dry-run` hold the command, not the
  key. A centre on another port than 8766: the machine's config gives `agents.system.mcp_servers` the server `kit`
  of `content/agents/system.json` with its URL (the object is taken whole, not joined).
- Every tool that changes something asks the owner first (`ask_first`: Claude Code's ask rules, which auto mode
  does not pass); by Remote Control the question reaches his phone. Reading asks nothing. The owner may change the
  list in the machine's config (`agents.system.ask_first`): the default is the open question D5 of
  `openspec/changes/control-panel/design.md`.
- What it cannot do: what the server has no tool for. `kit update`, `kit setup`, a machine of Incus made, started,
  stopped or deleted, a host added, a sign-in, a merge.

## Where it takes calls from

From where the centre's page is taken: loopback, a Tailscale address of the same user, a private network; a call
with the `Origin` of another site is refused. Then always an MCP key, from loopback and Tailscale too. The
protocol: one JSON-RPC message per POST, one JSON answer, versions 2025-06-18, 2025-03-26 and 2024-11-05; a GET is
405. A request's id is a string or an integer: one that is null, a boolean, a number with a fraction, a list or an
object gets 400 and -32600; a message with no id is a notification and gets 202 with no body.

## The tools

| Tool | Level | What it does |
|---|---|---|
| `hosts` | read | the centre's hosts, and the machines of each host of Incus with their state |
| `sessions` | read | a host's sessions: each its ID, project and agent, and the ended ones with when each ended and its first words (`kit list`) |
| `read` | read | a session's last messages (10 by default, 50 at most) and its state (`kit chat`); `after` gives only what is new |
| `tasks` | read | the tasks of a host's projects (`kit task list`) |
| `task` | read | one task's file (`kit task show`) |
| `say` | manage | a message typed into an idle session (`kit say`); a busy one gets nothing; the answer says whether its turn began |
| `task_add`, `task_answer` | manage | a new task; the answer to a task that asked |
| `start` | manage | a new session of a project of the host's config (`kit start PROJECT --new --known`): no folder made, no `owner/name` |
| `stop`, `restart` | manage | `kit kill`, `kit restart` |
| `task_give`, `task_run`, `task_drop` | manage | a task given to an agent; a project's open tasks given one after another (`agent` `""` stops after the one at work); a task dropped (its file stays) |

A tool that acts on a host takes `host`, and `machine` for a machine of a host of Incus. `start` needs a kit on the
host that has `--known`: an older one refuses it, and nothing starts.

## The log

`~/.config/agent-kit/centre/mcp.log` (mode 600; above 1 MiB it is moved to `mcp.log.1`): one line of JSON for each
call of a known key that changes something or is refused, with the key's name, the tool, the host, the session or
the project, a text's length in bytes (never its words) and `done`, `refused` or `failed`. A call refused before a
key is known is counted: one line a minute for each address (256 at most, the others together) with the count.
