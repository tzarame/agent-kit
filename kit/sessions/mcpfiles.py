"""mcpfiles.py - the MCP servers of Claude Code's own files, by name: the user's and the local ones of ~/.claude.json
and those of the .mcp.json files, read by the rules measured for the OpenSpec change mcp-in-config (its design.md,
Context). Only names are read and given; no value of a server, and no server is connected to. kit mcp lists them, and
the dry run of a start names those a session would hold beside the config's."""
import os

from kit import config


def shown(text):
    """the text with each character that is not printable as ?: Claude Code's files take names the config does not"""
    return "".join(c if c.isprintable() else "?" for c in text)


def _names(doc):
    """the names under mcpServers of a JSON object; none when it has no such object"""
    found = doc.get("mcpServers") if isinstance(doc, dict) else None
    return sorted(n for n in found if isinstance(n, str)) if isinstance(found, dict) else []


def doc(path):
    """the JSON object of the file; None when it is missing or cannot be read, for a reason of any kind"""
    try:
        return config.read_json(path)
    except (config.ConfigError, OSError, ValueError, RecursionError):
        return None


def servers(io):
    """[(name, scope, folder or None)]: the user's servers and the local ones of ~/.claude.json, then those of the
    .mcp.json of each folder Claude Code knows and of each project of the kit's config"""
    state = doc(io.claude_state) or {}
    found = [(n, "user", None) for n in _names(state)]
    known = state.get("projects") if isinstance(state.get("projects"), dict) else {}
    for folder in sorted(known):
        found += [(n, "local", folder) for n in _names(known[folder])]
    projects = (doc(io.config) or {}).get("projects")
    folders = set(known)
    for name, entry in projects.items() if isinstance(projects, dict) else ():
        if isinstance(entry, dict):
            folder = entry.get("folder") if isinstance(entry.get("folder"), str) else os.path.join(io.root, name)
            folders.add(os.path.abspath(io.expand(folder)))
    for folder in sorted(folders):
        found += [(n, "project", folder) for n in _names(doc(os.path.join(folder, ".mcp.json")))]
    return found


def _key(io, folder):
    """the key of ~/.claude.json a session in the folder reads its local servers from, a real path (measured,
    design.md): in a linked worktree, its common git folder, without its last part when that is .git; else the top
    of the working tree (a subfolder, a submodule, a repository whose git folder is elsewhere); else the folder"""
    dirs = io.git_dirs(folder)
    if not dirs:
        return os.path.realpath(folder)
    git, common, top = (os.path.realpath(d) for d in dirs)
    if git != common:
        return os.path.dirname(common) if os.path.basename(common) == ".git" else common
    return top


def outside(io, folder, project_config):
    """[(name, scope, folder or None)] of the servers of Claude Code's files a session in the folder starts, by the
    rules measured (mcp-in-config, design.md, Context): the user's; with project_config, the local ones of the
    folder's one key, and those of the .mcp.json of the folder and of each folder above it up to /. A file that
    cannot be read, for a reason of any kind, gives none"""
    state = doc(io.claude_state) or {}
    found = [(n, "user", None) for n in _names(state)]
    if not project_config:
        return found
    known = state.get("projects") if isinstance(state.get("projects"), dict) else {}
    try:
        key, here = _key(io, folder), os.path.realpath(folder)
    except (OSError, ValueError):
        return found
    for k in sorted(k for k in known if isinstance(k, str)):
        try:
            if os.path.realpath(k) == key:
                found += [(n, "local", k) for n in _names(known[k])]
        except (OSError, ValueError):
            continue
    while True:
        found += [(n, "project", here) for n in _names(doc(os.path.join(here, ".mcp.json")))]
        up = os.path.dirname(here)
        if up == here:
            return found
        here = up


def held(io, f, folder):
    """[(name, from, folder or None)] of the servers a session of the fields f holds in the folder: those of the
    config's joined set (config), then, when it is not strict, those of Claude Code's files it would start whose
    names the config's set does not have: the config's server of a name is the one started (measured)"""
    mine = f.get("mcp_servers") or {}
    rows = [(n, "config", None) for n in mine]
    if not f.get("mcp_strict"):
        rows += [r for r in outside(io, folder, f.get("project_config", True)) if r[0] not in mine]
    return rows
