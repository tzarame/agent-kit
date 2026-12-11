"""centre.py - the entry of the control centre: arguments, settings, the key, the server.
    python3 centre/centre.py [--port N] [--bind ADDR] [--wait SECONDS]   serve (default 127.0.0.1:8766); --bind
                    tailscale: on the machine's Tailscale address, asked for up to SECONDS (a unit can start before
                    Tailscale has it), 127.0.0.1 when it has none. kit centre runs it so (the change centre-run)
    python3 centre/centre.py mcp-key add NAME LEVEL [PROJECT...]   a key of the MCP server, printed once
    python3 centre/centre.py mcp-key list | remove NAME           its keys (never a key itself); one taken back
    python3 centre/centre.py mcp-key system      the system agent's key, into a file of its own, never printed
Port: --port, else AGENT_KIT_CENTRE_PORT, else 8766. The key is ~/.config/agent-kit/centre/key (made at the
first start). Standard library only."""
import argparse, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.join(HERE, "..", "dashboard"))
import access, http_api, store   # noqa: E402

DEFAULT_PORT = 8766
# the system agent (control-panel, decision 7): its key at the owner's level, for all projects, in a file of the
# centre's folder that is the answer of its MCP server's headersHelper (content/agents/system.json)
SYSTEM_KEY, SYSTEM_LEVEL, SYSTEM_HEADERS = "system", "manage", "system-headers.json"
REPO = os.path.dirname(HERE)


def version():
    """the repository's latest tag, else dev"""
    try:
        r = subprocess.run(["git", "-C", REPO, "describe", "--tags", "--abbrev=0"], capture_output=True, text=True,
                           timeout=5, stdin=subprocess.DEVNULL)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "dev"


def port_of(arg, env):
    port = arg if arg is not None else (env.get("AGENT_KIT_CENTRE_PORT") or DEFAULT_PORT)
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise SystemExit("the port is not a number: %r" % (port,))
    if not 0 < port < 65536:
        raise SystemExit("the port is out of range: %d" % port)
    return port


def mcp_key(argv, home, out=sys.stdout, err=sys.stderr):
    """the MCP server's keys (panel-orchestrator, R4): kept as their SHA-256 in the centre's folder; a key is
    printed once, when it is made, and the server reads the file at each call"""
    folder = os.path.join(home, ".config", "agent-kit", "centre")
    keys, headers = store.Store(folder), os.path.join(folder, SYSTEM_HEADERS)
    usage = ("usage: centre.py mcp-key add NAME LEVEL [PROJECT...] | list | remove NAME | system\n"
             "  LEVEL: %s (manage also types into sessions, starts, stops and restarts them, and gives tasks)\n"
             "  PROJECT: the key is for these projects only, by their names in the hosts' config; none: all\n"
             % " or ".join(store.MCP_LEVELS))
    try:
        if argv[:1] == ["add"] and len(argv) >= 3:
            key = keys.add_mcp_key(argv[1], argv[2], argv[3:])
            out.write(key + "\n")
            err.write("the key %s (%s, %s): shown this once; the centre keeps its hash only. A client sends it as "
                      "Authorization: Bearer KEY to /mcp\n" % (argv[1], argv[2], ", ".join(argv[3:]) or "all projects"))
            return 0
        if argv == ["list"]:
            for k in keys.mcp_keys():
                made = time.strftime("%Y-%m-%d", time.gmtime(k["made"])) if isinstance(k.get("made"), int) else "?"
                out.write("%s\t%s\t%s\t%s\n" % (k["name"], k.get("level"), ",".join(k.get("projects") or []) or "all",
                                                 made))
            return 0
        if argv == ["system"]:
            key = keys.add_mcp_key(SYSTEM_KEY, SYSTEM_LEVEL, renew=True)
            _private(headers, json.dumps({"Authorization": "Bearer " + key}) + "\n")
            err.write("the key %s (%s, all projects) is in %s for the system agent's session, and is not shown; one "
                      "made before is taken back. Its next connection to /mcp takes it\n"
                      % (SYSTEM_KEY, SYSTEM_LEVEL, headers))
            return 0
        if argv[:1] == ["remove"] and len(argv) == 2:
            try:
                keys.remove_mcp_key(argv[1])
            finally:   # the store first, then the file; with no key in the store the file goes too
                if argv[1] == SYSTEM_KEY and os.path.lexists(headers):
                    os.remove(headers)
            err.write("the key %s is taken back: refused from the next call on\n" % argv[1])
            return 0
    except store.Invalid as e:
        err.write("centre.py mcp-key: %s\n" % e)
        return 2
    except store.Missing:
        err.write("centre.py mcp-key: no key of that name (centre.py mcp-key list)\n")
        return 2
    except (OSError, ValueError) as e:
        err.write("centre.py mcp-key: the keys' file: %s\n" % e)
        return 1
    err.write(usage)
    return 2


def _private(path, text):
    """text into a new file of mode 600, then moved to path; its folder made, of mode 700. A file or a link left at
    the name of the new one is removed first, and the new one is made only where nothing is (no link followed)"""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    tmp = "%s.tmp%d" % (path, os.getpid())
    if os.path.lexists(tmp):
        os.remove(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.remove(tmp)
        raise


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["mcp-key"]:
        return mcp_key(argv[1:], os.path.expanduser("~"))
    ap = argparse.ArgumentParser(prog="centre.py", description="the control centre of the agent dashboards")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--wait", type=int, default=0)
    args = ap.parse_args(argv)

    home = os.path.expanduser("~")
    key = access.load_key(os.path.join(home, ".config", "agent-kit", "centre", "key"))
    cfg = {"port": port_of(args.port, os.environ)}
    with open(os.path.join(HERE, "page.html"), "rb") as f:
        page = f.read()
    api = http_api.Api(home, key, cfg, version(), page)
    bind = args.bind
    if bind == "tailscale":
        bind = access.tailscale_address(max(0, args.wait)) or "127.0.0.1"
        if bind == "127.0.0.1":
            print("no Tailscale address: the centre is on this machine only", flush=True)
    try:
        httpd = http_api.serve(bind, cfg["port"], api)
    except OSError as e:
        line = access.taken(e, "the centre", bind, cfg["port"])
        if line is None:
            raise
        print(line, file=sys.stderr, flush=True)
        return 1
    print("centre on http://%s:%d/" % (bind, httpd.server_address[1]), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
