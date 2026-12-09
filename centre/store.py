"""store.py - the centre's settings in ~/.config/agent-kit/centre/: machines.json (the machines added), groups.json
(the groups of agents), settings.json (the link addresses, the repository, the SSH add's owner key and install command), keys.json (machine name -> API key,
never sent to a browser), mcp-keys.json (the MCP server's keys: each its name, level, projects and SHA-256, never the
key itself). Every file is written whole,
atomically, mode 600, in a folder of mode 700. Only this module reads or writes these files."""
import hashlib, hmac, json, os, re, secrets, threading, time
from urllib.parse import urlsplit

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
AGENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}/[a-z0-9]{4}")
BAD_ADDRESS = "the address is http://HOST:PORT"


LINK_FIELDS = ("grafana", "langfuse")   # base addresses the agents' links open; "" when not set
# repo: owner/name of the GitHub repository for the settings; owner_key: the owner's public key put on machines added
# over SSH; install_cmd: the command that installs the kit there (the default when ""). All "" when not set.
# ssh_key: the file of the private key the centre signs in with over SSH ("" is ssh's own choice); ssh_user: the user
# it signs in as when root is refused ("" is the user who runs the centre).
SETTING_FIELDS = LINK_FIELDS + ("repo", "owner_key", "install_cmd", "ssh_key", "ssh_user")
SSH_KEY_RE = re.compile(r"/[A-Za-z0-9._/@+-]{1,400}")
SSH_USER_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
INCUS_PROJECT_RE = re.compile(r"[A-Za-z0-9_-]{1,63}")
REPO_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
OWNER_KEY_RE = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256) [A-Za-z0-9+/=]+( [A-Za-z0-9._@+=-]{1,64})?")


# a host has one or both of two roles (design decision 13): the centre reaches it itself to run agents on it
# (access), and it holds machines the centre makes and runs through its API (provider; Proxmox is planned)
HOST_ACCESS = ("local", "ssh")
HOST_PROVIDERS = ("incus",)
HOST_ADDRESS_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}")
SSH_JUMP_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}@[A-Za-z0-9][A-Za-z0-9.-]{0,252}(:[0-9]{1,5})?")   # USER@HOST[:PORT]


# the MCP server's levels, the second with the rights of the first (panel-orchestrator, design R3, R4): typing
# into a session is managing it
MCP_LEVELS = ("read", "manage")
MCP_KEY_PREFIX = "akm_"   # a key of the MCP server is told from the centre's own key at a glance


def mcp_hash(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class Invalid(ValueError):
    pass


class Missing(LookupError):
    pass


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def check_name(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise Invalid("the name: letters, digits, dot, dash, underscore; up to 64 characters")
    return name


def check_address(text):
    """http://HOST:PORT and nothing else: the address a dashboard is reached at."""
    if not isinstance(text, str):
        raise Invalid(BAD_ADDRESS)
    try:
        p = urlsplit(text)
        port = p.port
    except ValueError:
        raise Invalid(BAD_ADDRESS)
    host = p.hostname or ""
    if (p.scheme != "http" or not host or port is None or not 0 < port < 65536 or p.username or p.password
            or p.query or p.fragment or p.path not in ("", "/") or not re.fullmatch(r"[A-Za-z0-9.:-]+", host)):
        raise Invalid(BAD_ADDRESS)
    return "http://[%s]:%d" % (host, port) if ":" in host else "http://%s:%d" % (host, port)


def check_link(name, text):
    """an http or https base address with a host, no user, query or fragment; "" clears it"""
    if not isinstance(text, str):
        raise Invalid("%s: an address, as text" % name)
    text = text.strip()
    if not text:
        return ""
    try:
        p = urlsplit(text)
        p.port
    except ValueError:
        raise Invalid("%s: an http or https address" % name)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise Invalid("%s: an http or https address, with no user, query or fragment" % name)
    return text.rstrip("/")


def check_repo(text):
    """"" or owner/name of a GitHub repository"""
    if not isinstance(text, str):
        raise Invalid("repo: owner/name, as text")
    text = text.strip()
    if text and not REPO_RE.fullmatch(text):
        raise Invalid("repo: owner/name of a GitHub repository, letters, digits, dot, dash, underscore")
    return text


def check_owner_key(text):
    """"" or one line: a public key of ssh-ed25519, ssh-rsa or ecdsa-sha2-nistp256, then an optional comment"""
    if not isinstance(text, str) or any(c in text for c in "\r\n\0"):
        raise Invalid("owner_key: one line of a public key")
    text = text.strip()
    if text and not OWNER_KEY_RE.fullmatch(text):
        raise Invalid("owner_key: a public key line: ssh-ed25519, ssh-rsa or ecdsa-sha2-nistp256, then the key")
    return text


def check_install_cmd(text):
    """"" or one line of up to 500 characters: the command that installs the kit on a machine added over SSH"""
    if not isinstance(text, str) or any(c in text for c in "\r\n\0"):
        raise Invalid("install_cmd: one line, no newline")
    text = text.strip()
    if len(text) > 500:
        raise Invalid("install_cmd: up to 500 characters")
    return text


def check_ssh_key(text):
    """"" or the full path of a key file: letters, digits and . _ / @ + -"""
    if not isinstance(text, str) or (text.strip() and not SSH_KEY_RE.fullmatch(text.strip())):
        raise Invalid("ssh_key: the full path of a key file: letters, digits and . _ / @ + -")
    return text.strip()


def check_ssh_user(text):
    if not isinstance(text, str) or (text.strip() and not SSH_USER_RE.fullmatch(text.strip())):
        raise Invalid("ssh_user: lower case letters, digits, underscore and dash")
    return text.strip()


def check_host_address(text):
    """"" or the host name or IP address of a machine reached over SSH"""
    if not isinstance(text, str) or (text.strip() and not HOST_ADDRESS_RE.fullmatch(text.strip())):
        raise Invalid("address: a host name or an IP address: letters, digits, dots, colons and dashes")
    return text.strip()


def check_ssh_port(value):
    """0 (the port 22 of SSH) or a port, 1 to 65535; taken as a number or as its digits"""
    if value in (None, "", 0):
        return 0
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value.strip()):
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise Invalid("port: a number, 1 to 65535")
    return value


def check_ssh_jump(text):
    """"" or USER@HOST[:PORT]: the machine the centre goes through to reach the host (a name or an IPv4 address)"""
    if not isinstance(text, str) or (text.strip() and not SSH_JUMP_RE.fullmatch(text.strip())):
        raise Invalid("jump: USER@HOST or USER@HOST:PORT")
    text = text.strip()
    if ":" in text:
        check_ssh_port(text.rsplit(":", 1)[1])
    return text


def check_incus_url(text):
    """"" or https://HOST[:PORT] and nothing else: the address of the Incus server (https only)"""
    if not isinstance(text, str):
        raise Invalid("incus_url: an address, as text")
    text = text.strip()
    if not text:
        return ""
    try:
        p = urlsplit(text)
        p.port
    except ValueError:
        raise Invalid("incus_url: https://HOST[:PORT]")
    host = p.hostname or ""
    if (p.scheme != "https" or not host or p.username or p.password or p.query or p.fragment
            or p.path not in ("", "/") or not re.fullmatch(r"[A-Za-z0-9.:-]+", host)):
        raise Invalid("incus_url: https://HOST[:PORT], https only, with no user, path, query or fragment")
    return text.rstrip("/")


def check_incus_project(text):
    """"" (the default project) or a project name of letters, digits, underscore and dash, up to 63 characters"""
    if not isinstance(text, str):
        raise Invalid("incus_project: a project name, as text")
    text = text.strip()
    if text and not INCUS_PROJECT_RE.fullmatch(text):
        raise Invalid("incus_project: letters, digits, underscore and dash; up to 63 characters")
    return text


def clean_machines(data):
    """the machines of a saved file, each checked; a wrong one refuses the whole list"""
    if not isinstance(data, list):
        raise Invalid("machines: a list")
    clean, names = [], set()
    for m in data:
        if not isinstance(m, dict) or not isinstance(m.get("on"), bool):
            raise Invalid("a machine needs a name, an address, and on: true or false")
        name = check_name(m.get("name"))
        if name in names:
            raise Invalid("a machine named %s is there twice" % name)
        names.add(name)
        added = m.get("added") if isinstance(m.get("added"), str) else now()
        clean.append({"name": name, "address": check_address(m.get("address")), "on": m["on"], "added": added})
    return clean


def clean_groups(groups):
    if not isinstance(groups, list):
        raise Invalid("groups: a list")
    clean = []
    for g in groups:
        name = g.get("name") if isinstance(g, dict) else None
        agents = g.get("agents", []) if isinstance(g, dict) else None
        if not isinstance(name, str) or not name.strip() or len(name) > 64:
            raise Invalid("a group needs a name of 1 to 64 characters")
        if not isinstance(agents, list) or not all(isinstance(a, str) and AGENT_RE.fullmatch(a) for a in agents):
            raise Invalid("agents: a list of MACHINE/ID")
        clean.append({"name": name.strip(), "agents": agents})
    return clean


def clean_settings(data):
    if not isinstance(data, dict) or set(data) - set(SETTING_FIELDS):
        raise Invalid("settings: only %s" % ", ".join(SETTING_FIELDS))
    clean = {k: check_link(k, data.get(k, "")) for k in LINK_FIELDS}
    clean["repo"] = check_repo(data.get("repo", ""))
    clean["owner_key"] = check_owner_key(data.get("owner_key", ""))
    clean["install_cmd"] = check_install_cmd(data.get("install_cmd", ""))
    clean["ssh_key"] = check_ssh_key(data.get("ssh_key", ""))
    clean["ssh_user"] = check_ssh_user(data.get("ssh_user", ""))
    return clean


class Store:
    def __init__(self, folder):
        self.dir = folder
        self.lock = threading.RLock()

    def _read(self, name, default):
        try:
            with open(os.path.join(self.dir, name), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default

    def _write(self, name, data):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700)
        path = os.path.join(self.dir, name)
        tmp = "%s.tmp%d" % (path, os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, path)

    # machines: each {name, address, on, added}
    def machines(self):
        return self._read("machines.json", [])

    def machine(self, name):
        return next((m for m in self.machines() if m["name"] == name), None)

    def add(self, name, address, key=None):
        with self.lock:
            name, address = check_name(name), check_address(address)
            machines = self.machines()
            if any(m["name"] == name for m in machines):
                raise Invalid("a machine named %s is there already" % name)
            m = {"name": name, "address": address, "on": True, "added": now()}
            machines.append(m)
            self._write("machines.json", machines)
            if key:
                self._set_key(name, key)
            return m

    def update(self, name, changes):
        """changes: any of on (true|false), address, key ("" removes the key)."""
        with self.lock:
            machines = self.machines()
            m = next((x for x in machines if x["name"] == name), None)
            if m is None:
                raise Missing(name)
            if "on" in changes:
                if not isinstance(changes["on"], bool):
                    raise Invalid("on: true or false")
                m["on"] = changes["on"]
            if "address" in changes:
                m["address"] = check_address(changes["address"])
            if "key" in changes and not isinstance(changes["key"], str):
                raise Invalid("key: text")
            self._write("machines.json", machines)
            if "key" in changes:
                self._set_key(name, changes["key"])
            return m

    def remove(self, name):
        with self.lock:
            machines = self.machines()
            left = [m for m in machines if m["name"] != name]
            if len(left) == len(machines):
                raise Missing(name)
            self._write("machines.json", left)
            keys = self.keys()
            if name in keys:
                del keys[name]
                self._write("keys.json", keys)

    # hosts: each {name, access, address, user, port, jump, provider, url, project, added}. port: 0 is SSH's own 22;
    # jump: "" or USER@HOST[:PORT], the machine gone through. access: how the centre reaches the
    # host itself ("" when it does not); provider: what makes machines on it ("" when nothing). An Incus's
    # certificate files are in the incus module's folder of that name, the SSH key in ssh_add's, never here.
    def hosts(self):
        data = self._read("hosts.json", [])
        return data if isinstance(data, list) else []

    def host(self, name):
        h = next((h for h in self.hosts() if isinstance(h, dict) and h.get("name") == name), None)
        if h is None:
            raise Missing(name)
        return h

    def add_host(self, name, access="", address="", user="", provider="", url="", project="", port=0, jump=""):
        with self.lock:
            name = check_name(name)
            if access not in ("",) + HOST_ACCESS:
                raise Invalid("access: %s" % " or ".join(HOST_ACCESS))
            if provider not in ("",) + HOST_PROVIDERS:
                raise Invalid("provider: %s" % " or ".join(HOST_PROVIDERS))
            if not access and not provider:
                raise Invalid("a host has an access (%s), a provider (%s) or both"
                              % (", ".join(HOST_ACCESS), ", ".join(HOST_PROVIDERS)))
            address, user = check_host_address(address or ""), check_ssh_user(user or "")
            if access == "ssh" and not (address and user):
                raise Invalid("a host over SSH has an address and a user")
            port, jump = check_ssh_port(port), check_ssh_jump(jump or "")
            if access != "ssh":
                address = user = jump = ""
                port = 0
            url, project = check_incus_url(url or ""), check_incus_project(project or "")
            if provider and not url:
                raise Invalid("url: https://HOST[:PORT]")
            if not provider:
                url = project = ""
            hosts = self.hosts()
            if any(h.get("name") == name for h in hosts):
                raise Invalid("a host named %s is there already" % name)
            h = {"name": name, "access": access, "address": address, "user": user, "port": port, "jump": jump,
                 "provider": provider, "url": url, "project": project, "added": now()}
            self._write("hosts.json", hosts + [h])
            return h

    def remove_host(self, name):
        """the host leaves the list; its machines and its certificate files stay as they are"""
        with self.lock:
            hosts = self.hosts()
            left = [h for h in hosts if h.get("name") != name]
            if len(left) == len(hosts):
                raise Missing(name)
            self._write("hosts.json", left)

    # the MCP server's keys (panel-orchestrator, R4): each {name, level, projects, hash, made}. The file is read at
    # each call, so a key removed is refused from the next call on
    def mcp_keys(self):
        data = self._read("mcp-keys.json", [])
        return [k for k in data if isinstance(k, dict) and isinstance(k.get("name"), str)] if isinstance(data, list) else []

    def add_mcp_key(self, name, level, projects=(), renew=False):
        """a new key: its record kept with the key's SHA-256 only, the key returned to be shown once. A key is 32
        random bytes, so a hash with no salt is not turned back. projects: the projects it is limited to, none: all.
        renew: a key of that name is replaced in the same write, so there is no moment with none"""
        with self.lock:
            name = check_name(name)
            if level not in MCP_LEVELS:
                raise Invalid("the level: %s" % ", ".join(MCP_LEVELS))
            projects = list(projects)
            for p in projects:
                if not isinstance(p, str) or not NAME_RE.fullmatch(p) or ".." in p:
                    raise Invalid("a project: a name of letters, digits, dot, dash and underscore, as kit list shows it")
            keys = self.mcp_keys()
            if renew:
                keys = [k for k in keys if k["name"] != name]
            elif any(k["name"] == name for k in keys):
                raise Invalid("a key of that name is there: remove it first")
            key = MCP_KEY_PREFIX + secrets.token_urlsafe(32)
            self._write("mcp-keys.json", keys + [{"name": name, "level": level, "projects": sorted(set(projects)),
                                                   "hash": mcp_hash(key), "made": int(time.time())}])
            return key

    def remove_mcp_key(self, name):
        with self.lock:
            keys = self.mcp_keys()
            left = [k for k in keys if k["name"] != name]
            if len(left) == len(keys):
                raise Missing(name)
            self._write("mcp-keys.json", left)

    def mcp_key(self, key):
        """the record of the key a client presents, or None: an unknown key, or a record not in the store's form"""
        if not isinstance(key, str) or not key.startswith(MCP_KEY_PREFIX) or len(key) > 200:
            return None
        digest = mcp_hash(key)
        for k in self.mcp_keys():
            if isinstance(k.get("hash"), str) and hmac.compare_digest(k["hash"], digest):
                projects = k.get("projects") if isinstance(k.get("projects"), list) else None
                if k.get("level") not in MCP_LEVELS or projects is None or not all(isinstance(p, str) for p in projects):
                    return None
                return {"name": k["name"], "level": k["level"], "projects": projects}
        return None

    # keys: machine name -> key; read by remote.py only, never returned by the API
    def keys(self):
        return self._read("keys.json", {})

    def key(self, name):
        return self.keys().get(name)

    def _set_key(self, name, key):
        keys = self.keys()
        if key:
            keys[name] = key
        else:
            keys.pop(name, None)
        self._write("keys.json", keys)

    # groups: each {name, agents: ["MACHINE/ID", ...]}; for the eye only
    def groups(self):
        return self._read("groups.json", [])

    def set_groups(self, groups):
        with self.lock:
            clean = clean_groups(groups)
            self._write("groups.json", clean)
            return clean

    # settings: {grafana, langfuse, repo, owner_key, install_cmd, ssh_key, ssh_user}: the base addresses of the
    # logs and traces viewers (links only), the GitHub repository the centre keeps its settings in, and the SSH add's
    # settings. An Incus is a host of the list (hosts); the one the settings held before is moved there by adopt_incus()
    def settings(self):
        data = self._read("settings.json", {})
        return {k: data.get(k, "") if isinstance(data, dict) else "" for k in SETTING_FIELDS}

    def adopt_incus(self):
        """the one Incus the settings held before the hosts (incus_url, incus_project) becomes a host of the list:
        -> (the host's name or "", whether the settings still hold the old fields). A host with that address already
        there is kept as it is. The fields stay until forget_incus(), so a start that died half way does it again.
        Never raises: settings that cannot be read are left alone."""
        with self.lock:
            try:
                data = self._read("settings.json", {})
            except (ValueError, OSError):
                return "", False
            if not isinstance(data, dict) or not ("incus_url" in data or "incus_project" in data):
                return "", False
            try:
                url, project = check_incus_url(data.get("incus_url", "")), check_incus_project(data.get("incus_project", ""))
            except Invalid:
                return "", True
            if not url:
                return "", True
            hosts = self.hosts()
            name = next((h.get("name") for h in hosts if h.get("url") == url and h.get("project", "") == project), "")
            if not name:
                taken = {h.get("name") for h in hosts}
                name = next(n for n in ["incus"] + ["incus-%d" % i for i in range(2, 1000)] if n not in taken)
                self.add_host(name, provider="incus", url=url, project=project)
            return name, True

    def forget_incus(self):
        """the old fields leave the settings file; the others stay"""
        with self.lock:
            data = self._read("settings.json", {})
            if isinstance(data, dict):
                self._write("settings.json", {k: data.get(k, "") for k in SETTING_FIELDS})

    def set_settings(self, data):
        with self.lock:
            clean = clean_settings(data)
            self._write("settings.json", clean)
            return clean

    def replace(self, machines, groups, links):
        """the machines, groups and links of a saved file. All is checked before anything is written. A machine
        already here keeps its key; a new one comes in turned off with no key; the repo, owner_key and install_cmd fields stay as they are."""
        with self.lock:
            if not isinstance(links, dict):
                raise Invalid("links: an object")
            clean_m, clean_g = clean_machines(machines), clean_groups(groups)
            cur = self.settings()
            clean_s = clean_settings(dict(links, repo=cur["repo"], owner_key=cur["owner_key"], install_cmd=cur["install_cmd"],
                                          ssh_key=cur["ssh_key"], ssh_user=cur["ssh_user"]))
            old, keys = {m["name"] for m in self.machines()}, self.keys()
            for m in clean_m:
                if m["name"] not in old:
                    m["on"] = False
            kept = {m["name"]: keys[m["name"]] for m in clean_m if m["name"] in old and m["name"] in keys}
            self._write("machines.json", clean_m)
            self._write("groups.json", clean_g)
            self._write("settings.json", clean_s)
            self._write("keys.json", kept)
            return clean_m
