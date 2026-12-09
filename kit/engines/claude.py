"""claude.py - the engine Claude Code: from a session's fields to its command line, its environment and its MCP
servers' file. Pure, as kit/plan.py is: the fields, the texts and the ID are given. Also the build's form of a
role's agent file, which content/build writes and the start reads (split-agents-orchestrator)."""
import json, re

from kit import config, plan

BUILT = "built-agents.json"             # in the folder of agent-kit: the agents content/build made, PLUGIN:NAME each
# the build's form of an agent's file: a name and each tool begin with a letter and hold letters, digits, - and _;
# the description begins with a letter and holds letters, digits, spaces and . , ; ( ) - _, and ends with no space.
# ASCII alone, held whole. No value is a word a reader of YAML takes for other than text
FORM_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
FORM_TEXT = re.compile(r"[A-Za-z](?:[A-Za-z0-9 .,;()_-]*[A-Za-z0-9.,;()_-])?")
NOT_TEXT = ("null", "true", "false", "yes", "no", "on", "off", "y", "n")
DESCRIPTION = "The role %s of the kit, as a session; never start it as a subagent."


def kept_tools(f):
    """the tools of subagent_tools the session has not itself: kept for its subagents. With any, the session must
    name its own tools and have a system prompt of the kit: started as an agent with Claude Code's own prompt it
    would lose that prompt"""
    extra = [t for t in dict.fromkeys(f["subagent_tools"]) if t not in (f["tools"] or [])]
    if not extra:
        return []
    if not f["tools"]:
        raise plan.PlanError("subagent_tools: tools names no tool; the session's own tools must be listed, and "
                             "subagent_tools adds to them the tools only its subagents have")
    if f["system_prompt"] is None:
        raise plan.PlanError("subagent_tools: system_prompt is not set; the session is started as an agent, and "
                             "with no system_prompt it would lose Claude Code's own prompt")
    return extra


def session_texts(f, texts):
    """the texts of a session with a system_prompt, in their order: the file of system_prompt, the role without its
    header, the file of system_prompt_append, agent.md of agent-kit, then system-prompt.md and agent.md of each
    plugin of the field plugins, each plugin once and agent-kit left out; "" for one that is not there. The start
    gives the first two by --system-prompt and the rest by --append-system-prompt; content/build joins them all"""
    role = plan.body(texts.get("role", "")) if f["role"] is not None else ""
    plugins = texts.get("plugins", {})
    out = [texts.get("system_prompt", ""), role,
           texts.get("system_prompt_append", "") if f["system_prompt_append"] is not None else "",
           (plugins.get(plan.CORE) or {}).get("agent.md", "")]
    for n in dict.fromkeys(f["plugins"]):
        if n != plan.CORE:
            out += [(plugins.get(n) or {}).get(part, "") for part in plan.PLUGIN_TEXTS]
    return out


def _plain(value, form):
    return form.fullmatch(value) is not None and value.lower() not in NOT_TEXT


def agent_form(text):
    """(its name, its tools, its body) of an agent's file in the build's form, or None for any other text. The file
    begins with the lines ---, name: NAME, description: TEXT, disallowedTools: TOOL, TOOL (left out when there is no
    tool; each tool once) and ---, each ended by a line feed alone"""
    lines = text.split("\n") if isinstance(text, str) else []
    if len(lines) < 5 or lines[0] != "---":
        return None

    def value(line, key):
        return line[len(key) + 2:] if line.startswith(key + ": ") else None
    name, desc = value(lines[1], "name"), value(lines[2], "description")
    if lines[3] == "---":
        tools, end = [], 3
    else:
        listed = value(lines[3], "disallowedTools")
        if listed is None or lines[4] != "---" or len(lines) < 6:
            return None
        tools, end = listed.split(", "), 4
    if name is None or desc is None or not _plain(name, FORM_NAME) or not _plain(desc, FORM_TEXT):
        return None
    if not all(_plain(t, FORM_NAME) for t in tools) or len(set(tools)) != len(tools):
        return None
    return name, tools, "\n".join(lines[end + 1:])


def built_list(text):
    """the agents of the build's list (BUILT), from its text: a JSON array of strings PLUGIN:NAME; anything else,
    and no text, is no list: []"""
    try:
        doc = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return []
    if not isinstance(doc, list) or not all(isinstance(a, str) and config.PLUGIN_AGENT.fullmatch(a) for a in doc):
        return []
    return list(doc)


def chosen(f, names, texts, kept):
    """the rule of the start (split-agents-orchestrator, decision 2), which reads no file: (PLUGIN:NAME, k) when the
    session is started as the agent of plugin_agent, whose body is the first k of the session's texts; (None, the
    reason) when it is not, the first of the seven conditions that does not hold; (None, None) when plugin_agent is
    not set. names: the session's plugins; texts: what the start read (session_texts, "plugin_names" and
    "agent_files"); kept: the tools the session keeps for its subagents"""
    agent = f.get("plugin_agent")
    if agent is None:
        return None, None
    plugin, name = agent.split(":")
    if f["system_prompt"] is None:
        return None, "the session has no system_prompt"
    if plugin not in names:
        return None, "the session is not given the plugin %s" % plugin
    if (texts.get("plugin_names") or {}).get(plugin) != plugin:
        return None, "the plugin.json of %s does not name it %s" % (plugin, plugin)
    text = (texts.get("agent_files") or {}).get(agent)
    if text is None:
        return None, "the plugin %s has no agent %s" % (plugin, name)
    form = agent_form(text)
    if form is None or form[0] != name:
        return None, "the agent's file is not in the build's form"
    own = [t.strip() for t in session_texts(f, texts) if t and t.strip()]
    body = form[2].strip()
    k = next((k for k in range(1, len(own) + 1) if plan.prompt(*own[:k]).strip() == body), None)
    if k is None:
        return None, "the agent's text is not the session's"
    if set(form[1]) != set(kept):
        return None, "the agent's tools are not the session's"
    return agent, k


def not_taken(f, texts):
    """the reason a plugin_agent that is set is not taken, for the dry run's line; None when it is taken or not set"""
    agent, why = chosen(f, session_plugins(f, texts.get("subagents") or {}), texts, kept_tools(f))
    return None if agent else why


def session_plugins(f, subs):
    """the names of the session's plugins, as --plugin-dir gives them: agent-kit, the field's, each subagent's"""
    return list(dict.fromkeys([plan.CORE] + list(f["plugins"]) + [p for s in subs.values() for p in s["plugins"]]))


def denied(names, texts, taken=None):
    """the agents the session denies as subagents: each agent of the build's list (texts["built"]) whose plugin is
    one of names, in their order, whose plugin.json there names the plugin so (texts["plugin_names"]) and whose file
    there is in the build's form with its name (texts["agent_files"]); then taken, the agent the session is started
    as. Each once"""
    out, listed = [], texts.get("built") or []
    for p in names:
        if (texts.get("plugin_names") or {}).get(p) != p:
            continue
        for a in listed:
            plugin, name = a.split(":")
            form = agent_form((texts.get("agent_files") or {}).get(a)) if plugin == p else None
            if form is not None and form[0] == name:
                out.append(a)
    return list(dict.fromkeys(out + ([taken] if taken else [])))


def make(name, entry, f, sid, plugins, given, machine, talked, texts, mcp_file):
    """the session's config of engines.make, for `claude`; f is the fields with the start's keys over them"""
    # the size the session compacts at: compact_window by the session's model (a number, or an object by the model)
    compact = plan.window(f["compact_window"], f["model"] or "")
    if compact is not None and compact < config.COMPACT_MIN:
        # Claude Code refuses the flag and ends, and the session with it
        raise plan.PlanError("compact_window: %d is under %d, the least Claude Code takes for the size it compacts at"
                             % (compact, config.COMPACT_MIN))
    subs = texts.get("subagents") or {}
    if plan.SESSION_AGENT in subs:
        raise plan.PlanError("subagents: %s is the name the kit starts a session under" % plan.SESSION_AGENT)
    # a subagent's plugins come with it: its skills are theirs
    dirs = plan._plugin_dirs(list(f["plugins"]) + [p for s in subs.values() for p in s["plugins"]], plugins)
    env = dict(machine or {})
    for field, var in (("subagent_model", "CLAUDE_CODE_SUBAGENT_MODEL"), ("subagent_effort",
                                                                         "CLAUDE_CODE_SUBAGENT_EFFORT")):
        if f[field] is not None:
            env[var] = f[field]
    if f["idle_compact"] and f["idle_compact_from"] is not None:
        env[plan.IDLE_VAR] = str(f["idle_compact_from"])
    env[plan.SESSION_VAR] = sid
    env[plan.DESIGN_VAR] = f["design_dir"]
    if f["advisor"] == "off":
        env[plan.ADVISOR_VAR] = "1"
    if not f["claude_ai_connectors"]:
        env[plan.CONNECTORS_VAR] = "false"
    sp, role = f["system_prompt"], plan.body(texts.get("role", "")) if f["role"] is not None else ""
    env[plan.PROMPT_VAR] = "0" if sp is None else "1"
    env.update(f["env"])
    argv = ["claude"]
    for field in ("model", "effort"):
        if f[field] is not None:
            argv += ["--" + field, f[field]]
    session_name, rc_prefix = plan.names(name, sid, f)
    argv += ["--permission-mode", f["permission_mode"]]
    argv += (["--resume", talked] if isinstance(talked, str) else ["--continue"] if talked else []) \
        + ["--name", session_name] + dirs
    # a plugin of the session brings its own lines: its system-prompt.md (the subagents get it by the hook) and
    # its agent.md (the session only), after the agent's text, in the plugins' order
    own = [(n, texts.get("plugins", {}).get(n)) for n in dict.fromkeys(f["plugins"]) if n != plan.CORE]
    for_subagents = [plugins[n] + "/system-prompt.md" for n, t in own if t and t.get("system-prompt.md")]
    if any(":" in p for p in for_subagents):     # the hook splits the list at ":"
        raise plan.PlanError("kit start: a plugin's folder has a colon in its path, and its lines would not reach "
                        "the subagents: %s" % next(p for p in for_subagents if ":" in p))
    if for_subagents:
        env[plan.PLUGIN_PROMPTS_VAR] = ":".join(for_subagents)
    extra = kept_tools(f)
    names = session_plugins(f, subs)
    # the agent of plugin_agent, when its body is the first k of the session's texts: the session is started as
    # it, and the texts after them are appended
    taken, held = chosen(f, names, texts, extra)
    if sp is not None:
        # in place of Claude Code's prompt the session has the kit's, and the session's own lines of the kit come
        # with it. The snapshot off: a continued conversation gets the prompt of this start, not the one it began
        # with
        seq = session_texts(f, texts)
        if taken:
            argv += ["--system-prompt-snapshot", "off"]
            added = [t for t in seq if t and t.strip()][held:]
        else:
            argv += ["--system-prompt", plan.prompt(*seq[:2]), "--system-prompt-snapshot", "off"]
            added = seq[2:]
    else:
        # with Claude Code's own prompt, the agent's text is added to it, after the file of system_prompt_append
        added = [texts.get("system_prompt_append", "") if f["system_prompt_append"] is not None else "", role]
        for n, t in own:
            added += [t.get(part, "") for part in plan.PLUGIN_TEXTS] if t else []
    if any(t.strip() for t in added):
        argv += ["--append-system-prompt", plan.prompt(*added)]
    agents = {n: {k: s[k] for k in ("description", "prompt", "model", "effort") if s[k] is not None}
              for n, s in subs.items()}
    if taken:
        # the agent's file holds the session's prompt and takes the kept tools away by its disallowedTools
        argv += ["--agent", taken]
    elif extra:
        # started as this agent, the session has its own tools only. Claude Code 2.1.332 gives a session started
        # as an agent the agent's prompt and not the one of --system-prompt (seen in a live session), so the
        # agent's prompt is that same text. The agent takes away the subagents' tools by disallowedTools, not by
        # a list of its own: an agent's tools list drops every MCP tool it does not name (the claude.ai
        # connectors, a plugin's servers; measured on Claude Code 2.1.334, 2026-12-02), and --tools already
        # limits the built-in ones
        agents[plan.SESSION_AGENT] = {"description": "The session itself; never start it as a subagent.",
                                      "prompt": plan.prompt(*session_texts(f, texts)[:2]),
                                      "disallowedTools": extra}
        argv += ["--agent", plan.SESSION_AGENT]
    if agents:
        argv += ["--agents", json.dumps(agents, ensure_ascii=False, separators=(",", ":"))]
    if f["tools"] is not None:
        argv += ["--tools", ",".join(list(f["tools"]) + extra)]
    mcp = {"mcpServers": f["mcp_servers"]} if f["mcp_servers"] else None
    if mcp is not None:
        if mcp_file is None:
            raise plan.PlanError("mcp_servers: no file for the session's MCP servers")
        argv += ["--mcp-config", mcp_file]
    if f["mcp_strict"]:
        argv += ["--strict-mcp-config"]
    if not f["project_config"]:
        argv += ["--setting-sources", "user"]
    if f["remote_control"]:
        argv += ["--remote-control", "--remote-control-session-name-prefix", rc_prefix]
    if not f["prompt_suggestions"]:
        argv += ["--prompt-suggestions", "false"]
    s = plan._settings(f, denied(names, texts, taken))
    if s is not None:
        argv += ["--settings", s]
    if f["fallback_model"] is not None:
        argv += ["--fallback-model", f["fallback_model"]]
    if f["advisor"] not in ("off", "default"):
        argv += ["--advisor", f["advisor"]]
    if compact is not None:
        argv += ["--autocompact", str(compact)]
    unset = [v for v in (plan.WINDOW_VAR, plan.IDLE_VAR, plan.ADVISOR_VAR, plan.CONNECTORS_VAR, plan.ROLE_VAR, plan.TASK_VAR,
                         plan.UNWATCHED_VAR, plan.PLUGIN_PROMPTS_VAR, "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_SUBAGENT_EFFORT")
             if v not in env]
    return {"id": sid, "project": name, "folder": entry["folder"], "repo": entry.get("repo") or None, "config": f,
            "keys": list(given), "env": env, "unset": unset,
            "mcp": {"file": mcp_file, "content": mcp} if mcp is not None else None, "argv": argv}
