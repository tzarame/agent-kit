# The kit's plugins

Each folder here is a plugin of Claude Code, in its own format: `.claude-plugin/plugin.json`, `skills/NAME/SKILL.md`,
`agents/NAME.md`, `hooks/hooks.json`, `bin/` (put on the session's `PATH`). The kit gives a session its plugins with
`--plugin-dir`: `agent-kit` first, always, then the plugin of the session's agent (the field `agent`, `dev` by default,
or `--agent NAME`), then those of the field `plugins`, or of the start's keys `--plugin NAME`. The marketplace at the root, `.claude-plugin/marketplace.json`, lists the same plugins for a
`claude` started without the kit. A skill is in one plugin only; what two plugins need is in `agent-kit`.
`tests/test_plugins.py` checks all of this.

A plugin is packaging only. A skill is loaded by a call of Skill and is never in the prompt.

## The roles as agents

A role of the kit is the agent of its plugin's own name: `design:design`, `dev:dev`, `qa:qa`, `spec:spec`,
`toolsmith:toolsmith`, `tutor:tutor`. The file `agents/ROLE.md` of the plugin is built, not written by hand:
`content/build` joins the texts a start of the kit joins for that description (the common rules, the role's text of
`content/agents/ROLE.md`, the session's own lines of `agent-kit`, then the lines of each plugin the description names)
and writes the tools the session keeps for its subagents as `disallowedTools`. It also writes the list of the agents
it built, `agent-kit/built-agents.json`. After a change of any of these texts or of a description, run
`content/build`; `content/build --check` (and `tests/test_build.py`) names each file that is stale.

A plain `claude`, with no kit, takes a role so:

    claude --plugin-dir content/plugins/agent-kit --plugin-dir content/plugins/design --agent design:design

or from the marketplace of this repository (`claude plugin marketplace add` with the repository or a clone's folder,
`claude plugin install design@agent-kit`), then `claude --agent design:design`. A role's skills come from its own plugin and from these others, which are named
by hand (`--plugin-dir`, or installed): `spec` takes `openspec` and `dev`; `toolsmith` takes `dev` and `openspec`; the
others none. Without them the role has their lines in its prompt, and not their skills.

What a plain `claude` does not get of a start of the kit: the tools list (`--tools`: the session has all of Claude
Code's tools but those its agent's `disallowedTools` takes away); the skills, the built-in plugins and the subagents
the description turns off; the plugins' lines for its subagents (`AGENT_KIT_PLUGIN_PROMPTS`); the deny of the roles'
agents as subagents (a session of `toolsmith` sees `dev:dev` on its list of subagents); the model, the effort, the
window and the rest of the config. A conversation it continues keeps the role's text it began with: a changed text
reaches it only with `--system-prompt-snapshot off`.

Each role's plugin names `agent-kit` as its dependency, and no other plugin (`"dependencies": ["agent-kit"]`). So
`agent-kit` comes with a role: its rules for each subagent, its hooks (the gate's approval kept for the reviewer, the
`Stop` hook on an `ssh` line for the owner, the analyst's `Stop` hook, which does nothing without the kit's
`dashboard/`), its skills and its five subagents. Given by `--plugin-dir` without `agent-kit`, a role's plugin is not
loaded at all, with no word but in Claude Code's debug log. From the marketplace, `agent-kit` is installed with it
(Claude Code's documentation; not run here).

A session of the kit is started as the role's agent when the description names it (`plugin_agent`) and its body is
what the start would join; else by the road of texts, as before (`docs/config.md`, `plugin_agent`).

A plugin of this folder is found before one of `~/.local/share/agent-kit/plugins/NAME` (a plugin fetched from
elsewhere), so a fetched plugin cannot take the name of one of the kit.

## agent-kit

What every session has.

- `system-prompt.md`: the rules of the session and of each subagent: the `From:` line, OpenSpec, commit and push,
  the care before a change.
- `agent.md`: the rules of the session only: the answers, the review of a change, what to give a subagent.
- `subagent.md`: the rules of a subagent only. `agents/subagent.md` is the same text as a subagent's definition.
- `skills/security`, `skills/owner-run`: needed by every kind of work. `bin/owner-run` and `agents/owner-review.md` are
  the gate of a command for the owner (the skill `owner-run` says how).

| Event | Script | What it does |
|---|---|---|
| `SessionStart` | `scripts/session-rules.sh` | Nothing in a session of the kit (`AGENT_KIT_PROMPT`), nor in a session started as an agent of `built-agents.json` (Claude Code names it in the hook's input, `agent_type`): such a session has the rules in its prompt. Else gives the session `system-prompt.md`, `agent.md` and its agent's text; again after a compaction and a resume. An input or a list it cannot read gives the rules. |
| `SubagentStart` | `scripts/subagent-rules.sh` | Gives each subagent `system-prompt.md` and `subagent.md`. |
| `PreToolUse` (Bash) | `scripts/owner-approve.sh` | Denies `owner-run approve` to all but the reviewer `owner-review`, so the agent that wrote a script cannot approve it. |
| `PreToolUse` (Agent) | `scripts/subagent-model.sh` | Denies a subagent call that names a model other than `haiku` or `sonnet`; a call with no model passes. |
| `Stop` | `scripts/owner-stop.sh` | Stops a final message that gives the owner an `ssh` line to this machine the gate did not print. |

## dev

Architecture, development and deploy: the agent `dev`, the default one of a session, and the skills `development`,
`app-architecture`, `system-design`, `architecture-decisions`, `infrastructure`.

## design

How a thing looks and how an interface works: the agent `design` and the skills `design`, `ui-ux`.

## qa

Quality assurance: the agent `qa`, the skill `testing`, and a `PreToolUse` hook (`scripts/no-code.sh`) that refuses `Write`, `Edit`
and `NotebookEdit` of a file inside the session's folder: a finding is reported, not fixed. It is not a lock: a shell
command is not checked, and a file outside the folder (a scratch script) is allowed.

## spec

Planning in OpenSpec: the agent `spec`, and a `PreToolUse` hook (`scripts/openspec-only.sh`) that refuses `Write`,
`Edit` and `NotebookEdit` of a file inside the session's folder but outside its `openspec/`. It has no skill of its
own: its profile names the plugins `openspec` and `dev`, for example
`{"profiles": {"plan": {"agent": "spec", "plugins": ["openspec", "dev"]}}}`. Like qa's hook, it is not a lock.

## toolsmith

The agent that works on the kit itself. `skills/claude-code`: where Claude Code is set and what wins when a name
is in two places. Its agent takes `dev` and `openspec` too.

## openspec

[OpenSpec](https://github.com/Fission-AI/OpenSpec) for a project: no agent, and not given by default. Name it in
the field `plugins` of a project, or start with `--plugin openspec`.

- `bin/openspec`: the program. Its first call downloads the release the skills were written for into
  `~/.local/share/agent-kit/openspec/VERSION` (about 90 MB), with OpenSpec's install script of the same tag, which
  checks the program against the release's checksums. An `openspec` the user installed is not touched; one earlier
  on the `PATH` is run in its place. The usage statistics are off.
- `skills/openspec-*`: OpenSpec's own six skills (MIT, `LICENSE.OpenSpec`), as `openspec init` writes them for
  Claude Code. They come with the plugin, so `openspec init` here writes only the project's `openspec/` folder and
  no file of Claude Code in the project.
- A new version: change `VERSION` in `bin/openspec`, run `openspec update` in this repository and copy
  `.claude/skills/openspec-*` here; `tests/test_plugins.py` fails while the two differ.

## tutor

Teaching: the agent `tutor` and the skill `socratic-tutor`, Jane Street's, copied unchanged under its MIT license
(`skills/socratic-tutor/NOTICE.md` names the commit). The tutor keeps exercises and the saved state of a course in
`~/learning/TOPIC/`, not in the project.
