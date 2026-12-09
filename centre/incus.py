"""incus.py - the centre's Incus: the machines made and run with Incus, containers and virtual machines, reached over
Incus's HTTPS REST API (version 1.0) inside Tailscale. Tried on Incus 6.0.4 (the staging machine, 2026-12-05): the lists,
create, start, stop, an operation waited for, a profile written. Every answer is read defensively (a missing field is ""
or [], never a crash).

A host of the centre's list (store.hosts) is asked with the settings host_settings() makes of it; its certificate
files are in ~/.config/agent-kit/centre/incus/hosts/NAME/, made by enroll(): the centre's own key and certificate
(openssl), and the server's certificate as it was at the first contact, pinned from then on. The owner then lets the
certificate in on the server (TRUST says how). An Incus is asked only as a host: the one Incus the settings held
before the hosts is moved into the list at the centre's start (adopt_old), with its certificate files.

A machine gets the kit by install_kit(): a git bundle of the centre's own copy is put into it (the files API) and the
kit's set-up is run there as the user of KIT_CLOUD_INIT (the exec API, its output recorded); no secret goes with it.

The client certificate and its key of the settings' Incus are files the owner puts on the centre machine, in ~/.config/agent-kit/centre/incus/:
client.crt and client.key (client.key: no access for the group or others), and optionally server.crt, the server's certificate, which is
trusted and pinned (the host name is not checked then, since Incus certificates are self-signed). Without server.crt the
server is checked against the system's authorities. Certificate checking is never turned off. The files' content never
leaves this module: files() says only whether each one is there.

Every request carries ?project=NAME: the settings' incus_project, "default" when empty. call() never raises: it returns
{"ok": true, "data": the answer's metadata} or {"ok": false, "error": "short text"}; an input refused before any request
also has "invalid": true. instances(), profiles() and images() return {"ok": true, "instances"|"profiles"|"images": [...]}.

The shapes (Incus REST API 1.0):
- a sync answer is {"type": "sync", "metadata": ...}; an error answer has "error": "text" and an HTTP status of 4xx or 5xx.
- start, stop and create answer with an async operation, {"type": "async", "metadata": {"id": ...}}. It is read each
  PAUSE seconds for WAIT seconds (GET /1.0/operations/ID; its /wait answered with no operation on Incus 6.0.4): the
  answer then has "done": true, or "done": false with "operation": ID to ask again with operation() and "progress":
  what it says of itself; an operation that failed is {"ok": false, "error": its text}. Incus keeps an operation
  that is over for a few seconds only: one it no longer has is "done": true with "over": true, its end not known.
- GET /1.0/instances?recursion=2: a list of {name, status, type, profiles: [names], state: {network: {NIC: {addresses:
  [{family, address, scope}]}}}}; type is container or virtual-machine.
- GET /1.0/profiles?recursion=1: a list of {name, description, config: {"cloud-init.user-data": text}}.
- GET /1.0/images?recursion=1: a list of {fingerprint, properties: {description}, aliases: [{name}]}; a description
  at the top level is read too.

An image is a fingerprint or an alias of the server's own images, or images:ALIAS, pulled from the public server of
REMOTES. A machine's or a profile's cloud-init is the text of the key cloud-init.user-data.

Not in this version: deleting a machine or a profile (destructive, so left out on purpose), a retry of a failed call
(the owner starts it again), more than one project."""
import hashlib, json, os, re, ssl, subprocess, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
import store

FOLDER = ("agent-kit", "centre", "incus")   # under the home: ~/.config/agent-kit/centre/incus
CLIENT_CRT, CLIENT_KEY, SERVER_CRT = "client.crt", "client.key", "server.crt"
DEFAULT_PROJECT = "default"
TIMEOUT = 15        # seconds for one request
STOP_TIMEOUT = 30   # seconds Incus gives a machine to start or stop
MAX_ANSWER = 4 * 1024 * 1024
ERR_MAX = 200
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}")
FINGERPRINT_RE = re.compile(r"[0-9a-f]{12,64}")
ALIAS_RE = re.compile(r"[A-Za-z0-9._/-]{1,100}")
OPERATION_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
REMOTES = {"images": "https://images.linuxcontainers.org"}   # NAME:ALIAS is pulled from it (simplestreams)
TYPES = ("container", "virtual-machine")
WAIT, PAUSE = 10, 1  # seconds one request waits for an operation, and between two reads of it
OP_ERR_HEAD, OP_ERR_TAIL = 150, 350   # of a long error of an operation: its cause is at the end
CLOUD_INIT = "cloud-init.user-data"
CLOUD_INIT_MAX = 64 * 1024
PROFILES_MAX = 5
LONG = 120          # seconds for a file put into a machine
BUNDLE_MAX = 200 * 1024 * 1024
OUT_TAIL = 1500     # characters kept of a command's output
KIT_USER = "agent"
KIT_PATH = "/tmp/agent-kit.bundle"
# the cloud-init of a machine that is to hold the kit: its packages and the user the agent runs as (never root)
KIT_CLOUD_INIT = """#cloud-config
package_update: true
packages: [git, tmux, curl, python3, ca-certificates]
users:
  - name: %s
    shell: /bin/bash
""" % KIT_USER
# run in the machine as root: wait for cloud-init, then as the user take the kit from the bundle, once, and set it up
KIT_INSTALL = ("cloud-init status --wait >/dev/null 2>&1; id %(u)s >/dev/null 2>&1 || { echo 'no user %(u)s: make the "
               "machine with the kit cloud-init'; exit 3; }; su - %(u)s -c 'test -d ~/.agent-kit || git -c init.defaultBranch=main "
               "-c advice.detachedHead=false clone -q %(p)s ~/.agent-kit; ~/.agent-kit/bin/kit setup --no-update --no-start </dev/null' 2>&1"
               % {"u": KIT_USER, "p": KIT_PATH})
TRUST = "on the Incus server, as root: incus config trust add-certificate FILE --restricted --projects PROJECT --name agent-kit-centre"
NOT_SET = "Incus is not set: the host has no address"
OPEN = None   # the test hook: OPEN(request, context, timeout) -> the answer's bytes; None for the real one

ENROLL = threading.Lock()   # one enrolment at a time: a key and its certificate are of one openssl run


class Failed(Exception):
    """a step that cannot be done; its text is the answer's error"""


def host_settings(host):
    """the settings a host of the store is asked with"""
    return {"incus_url": host.get("url", ""), "incus_project": host.get("project", ""), "incus_host": host.get("name", "")}


def folder(home, settings=None):
    """the certificate folder: a host's own when the settings name one (a checked name), else the settings' Incus's"""
    base = os.path.join(home, ".config", *FOLDER)
    host = (settings or {}).get("incus_host")
    if host:
        return os.path.join(base, "hosts", store.check_name(host))
    return base


def adopt_old(home, name):
    """the certificate files of the settings' one Incus copied into the folder of the host it became, where none is
    there yet; the old files stay. Each is written whole beside its place and then moved there. Never raises:
    -> whether every file that was to be copied is there."""
    try:
        base, d = folder(home), folder(home, {"incus_host": name})
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
        for n in (CLIENT_CRT, CLIENT_KEY, SERVER_CRT):
            src, dst = os.path.join(base, n), os.path.join(d, n)
            if not os.path.isfile(src) or os.path.lexists(dst):
                continue
            with open(src, "rb") as f:
                data = f.read()
            fd, tmp = tempfile.mkstemp(dir=d)   # mode 600
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
                os.replace(tmp, dst)
            except OSError:
                os.unlink(tmp)
                raise
    except (OSError, store.Invalid):
        return False
    return True


def files(home, settings=None):
    """which certificate files are there: {name: bool}. Never their content."""
    d = folder(home, settings)
    return {n: os.path.isfile(os.path.join(d, n)) for n in (CLIENT_CRT, CLIENT_KEY, SERVER_CRT)}


def ssl_context(home, settings=None):
    """the TLS context: the client certificate, and the server checked against server.crt (pinned) or the system's
    authorities. Raises Failed. Certificate checking stays on (verify_mode is CERT_REQUIRED)."""
    d = folder(home, settings)
    crt, key, server = (os.path.join(d, n) for n in (CLIENT_CRT, CLIENT_KEY, SERVER_CRT))
    if not os.path.isfile(crt) or not os.path.isfile(key):
        raise Failed("the client certificate and its key are not there: put client.crt and client.key in ~/%s"
                     % os.path.relpath(d, home))
    if os.stat(key).st_mode & 0o077:
        raise Failed("client.key must give no access to the group or others (chmod 600)")
    pinned = os.path.isfile(server)
    try:
        ctx = ssl.create_default_context(cafile=server if pinned else None)
        if pinned:
            ctx.check_hostname = False   # the pinned certificate is the check: Incus's own is self-signed
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_cert_chain(crt, key)
    except (OSError, ssl.SSLError):
        raise Failed("the client certificate or its key could not be read")
    return ctx


def refused(text):
    return {"ok": False, "invalid": True, "error": text}


def name_refused(text, what):
    """None when the text is a machine or profile name; else the refusal"""
    if isinstance(text, str) and NAME_RE.fullmatch(text):
        return None
    return refused("%s: letters, digits and dash, not starting with a dash, up to 63 characters" % what)


def short(text):
    return (text or "").strip()[:ERR_MAX]


def _open(req, ctx, timeout):
    """the real request: no proxy from the environment (the address is inside Tailscale), the context given"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
    with opener.open(req, timeout=timeout) as r:
        return r.read(MAX_ANSWER + 1)


def _http_error(e):
    """the server's error text when its answer has one, else the status"""
    try:
        obj = json.loads(e.read(65536).decode("utf-8"))
        text = obj.get("error") if isinstance(obj, dict) else None
    except (OSError, AttributeError, ValueError):
        text = None
    return short(text) if isinstance(text, str) and text.strip() else "Incus answered HTTP %d" % e.code


def call(home, settings, method, path, body=None, raw=None, headers=None, timeout=None, plain=False):
    """one request to Incus: -> {"ok": true, "data": metadata} or {"ok": false, "error": text}. Never raises.
    raw: bytes sent as they are, in place of a JSON body. plain: the answer is a file's bytes, given as text."""
    try:
        url = store.check_incus_url((settings or {}).get("incus_url"))
        project = store.check_incus_project((settings or {}).get("incus_project")) or DEFAULT_PROJECT
    except store.Invalid as e:
        return refused(short(str(e)))
    if not url:
        return refused(NOT_SET)
    try:
        ctx = ssl_context(home, settings)
    except Failed as e:
        return {"ok": False, "error": short(str(e))}
    sep = "&" if "?" in path else "?"
    full = "%s%s%s%s" % (url, path, sep, urllib.parse.urlencode({"project": project}))
    data = raw if raw is not None else None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(full, data=data, method=method, headers=dict(
        {"Accept": "application/json", "Content-Type": "application/json"}, **(headers or {})))
    try:
        raw = (OPEN or _open)(req, ctx, timeout or TIMEOUT)
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": _http_error(e), "status": e.code}
    except OSError as e:
        return {"ok": False, "error": "Incus did not answer: %s" % type(e).__name__}
    if len(raw) > MAX_ANSWER:
        return {"ok": False, "error": "Incus answered with more than 4 MB"}
    if plain:
        return {"ok": True, "data": raw.decode("utf-8", "replace")}
    try:
        obj = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except (UnicodeDecodeError, ValueError):
        obj = None
    if not isinstance(obj, dict):
        return {"ok": False, "error": "Incus answered in a form the centre does not read"}
    return {"ok": True, "data": obj.get("metadata")}


def listed(data):
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def text_of(x):
    return x if isinstance(x, str) else ""


def strings(x):
    return [s for s in x if isinstance(s, str)] if isinstance(x, list) else []


def addresses(state):
    """a machine's own addresses of its state: the global ones of each interface but lo"""
    net = state.get("network") if isinstance(state, dict) else None
    out = []
    for nic, n in sorted(net.items()) if isinstance(net, dict) else ():
        if nic != "lo" and isinstance(n, dict):
            out += [text_of(a.get("address")) for a in listed(n.get("addresses"))
                    if a.get("scope") == "global" and text_of(a.get("address"))]
    return out


def instances(home, settings):
    got = call(home, settings, "GET", "/1.0/instances?recursion=2")
    if not got["ok"]:
        return got
    return {"ok": True, "instances": [{"name": text_of(i.get("name")), "status": text_of(i.get("status")),
                                       "type": text_of(i.get("type")), "profiles": strings(i.get("profiles")),
                                       "addresses": addresses(i.get("state"))}
                                      for i in listed(got["data"])]}


def _ended(op):
    """an operation's end: {"ok": true, "done": bool, "operation": ID when not done} or its failure"""
    op = op if isinstance(op, dict) else {}
    code = op.get("status_code")
    if code == 200:
        end, said = {"ok": True, "done": True}, op.get("metadata")
        if isinstance(said, dict) and isinstance(said.get("return"), int):   # a command run in a machine
            end["return"] = said["return"]
            end["logs"] = [v for _, v in sorted(strings_of(said.get("output")).items())]
        return end
    if isinstance(code, int) and code >= 400:
        err = " ".join(text_of(op.get("err")).split())
        if len(err) > OP_ERR_HEAD + OP_ERR_TAIL:
            err = err[:OP_ERR_HEAD] + " ... " + err[-OP_ERR_TAIL:]
        return {"ok": False, "error": err or "the operation ended as %s" % (text_of(op.get("status")) or code)}
    said = op.get("metadata")
    return {"ok": True, "done": False, "operation": text_of(op.get("id")),
            "progress": "; ".join(short(v) for _, v in sorted(said.items()) if isinstance(v, str))[:ERR_MAX]
            if isinstance(said, dict) else ""}


def _left(until):
    """under a deadline (UNTIL), the timeout of the next request: the seconds left, TIMEOUT at most; 0 when fewer
    than a hundredth is left, and the request is not made"""
    left = until - time.monotonic()
    return min(TIMEOUT, left) if left > 0.01 else 0


def operation(home, settings, op_id, seconds=WAIT, tail=OUT_TAIL, deadline=False):
    """an operation read until it is over, up to seconds: its end as _ended says it; tail: the characters kept of
    a command's output. Each request waits TIMEOUT; with deadline (kit list's ask, which has an end of its own) the
    requests, the pauses and the reading of the output all end by the seconds' end, and an output not read by then
    is the answer "done": false"""
    if not (isinstance(op_id, str) and OPERATION_RE.fullmatch(op_id)):
        return refused("the operation: its ID, as Incus gave it")
    until = time.monotonic() + seconds
    late = {"ok": True, "done": False, "operation": op_id, "progress": ""}
    while True:
        wait = _left(until) if deadline else TIMEOUT
        if not wait:
            return late
        got = call(home, settings, "GET", "/1.0/operations/%s" % op_id, timeout=wait)
        if not got["ok"]:
            return {"ok": True, "done": True, "over": True} if got.get("status") == 404 else got
        end = _ended(got["data"])
        if not end["ok"] or end["done"] or time.monotonic() >= until:
            if "logs" in end:
                end["output"] = _output(home, settings, end.pop("logs"), tail, until if deadline else None)
                if end["output"] is None:
                    return late
            return end
        time.sleep(min(PAUSE, max(0.0, until - time.monotonic())) if deadline else PAUSE)


def strings_of(x):
    return {k: v for k, v in x.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(x, dict) else {}


def _output(home, settings, logs, tail=OUT_TAIL, until=None):
    """the end of what a command wrote: its recorded output files (stdout, then stderr), read from Incus, each
    request waiting TIMEOUT; under a deadline (UNTIL) the seconds left, and None when it came before each was read"""
    text = ""
    for path in logs:
        if re.fullmatch(r"/1\.0/instances/[A-Za-z0-9-]+/logs/(exec-output/)?[A-Za-z0-9_-][A-Za-z0-9._-]*", path):
            wait = TIMEOUT if until is None else _left(until)
            if not wait:
                return None
            got = call(home, settings, "GET", path, plain=True, timeout=wait)
            if not got["ok"] and until is not None and not _left(until):
                return None
            text += got["data"] if got["ok"] else ""
    return text[-tail:]


def finished(home, settings, got, seconds=WAIT, tail=OUT_TAIL, deadline=False):
    """the answer of a call that began an operation, with the operation waited for (deadline: as operation())"""
    if not got["ok"]:
        return got
    op = got["data"] if isinstance(got["data"], dict) else {}
    if not OPERATION_RE.fullmatch(text_of(op.get("id"))):
        return {"ok": False, "error": "Incus began no operation the centre can read"}
    return operation(home, settings, op["id"], seconds, tail, deadline)


def profiles(home, settings):
    got = call(home, settings, "GET", "/1.0/profiles?recursion=1")
    if not got["ok"]:
        return got
    out = []
    for p in listed(got["data"]):
        config = p.get("config") if isinstance(p.get("config"), dict) else {}
        out.append({"name": text_of(p.get("name")), "description": text_of(p.get("description")),
                    "cloud_init": text_of(config.get(CLOUD_INIT))})
    return {"ok": True, "profiles": out}


def images(home, settings):
    got = call(home, settings, "GET", "/1.0/images?recursion=1")
    if not got["ok"]:
        return got
    out = []
    for im in listed(got["data"]):
        props = im.get("properties") if isinstance(im.get("properties"), dict) else {}
        aliases = [a.get("name") if isinstance(a, dict) else a for a in (im.get("aliases") or []) if isinstance(a, (str, dict))]
        out.append({"fingerprint": text_of(im.get("fingerprint")),
                    "description": text_of(im.get("description")) or text_of(props.get("description")),
                    "aliases": [text_of(a) for a in aliases if text_of(a)]})
    return {"ok": True, "images": out}


def state(home, settings, name, action):
    """start or stop a machine: PUT /1.0/instances/NAME/state. The name is checked before any request."""
    bad = name_refused(name, "the machine name")
    if bad:
        return bad
    if action not in ("start", "stop"):
        return refused("the action is start or stop")
    return finished(home, settings, call(home, settings, "PUT", "/1.0/instances/%s/state" % name,
                                         {"action": action, "timeout": STOP_TIMEOUT}))


def cloud_init_refused(text):
    """None when the text is a cloud-init of a machine or a profile ("" is none); else the refusal"""
    if not isinstance(text, str) or len(text.encode("utf-8")) > CLOUD_INIT_MAX:
        return refused("the cloud-init: text, up to 64 KB")
    if text.strip() and not text.startswith("#cloud-config\n"):
        return refused("the cloud-init: its first line is #cloud-config")
    return None


def _source(image):
    """the source of a machine for an image: a fingerprint, an alias, or REMOTE:ALIAS of a public server; None when
    the text is none of them. An alias with ".." or a leading "/" is refused too, on top of the pattern"""
    if not isinstance(image, str):
        return None
    if FINGERPRINT_RE.fullmatch(image):
        return {"type": "image", "fingerprint": image}
    remote, sep, alias = image.partition(":")
    if not sep:
        remote, alias = "", image
    if not ALIAS_RE.fullmatch(alias) or ".." in alias or alias.startswith("/") or (sep and remote not in REMOTES):
        return None
    if sep:
        return {"type": "image", "mode": "pull", "server": REMOTES[remote], "protocol": "simplestreams", "alias": alias}
    return {"type": "image", "alias": alias}


def create(home, settings, name, profiles, image, kind="container", cloud_init=""):
    """make a machine of a kind (TYPES) from its profiles, in their order, and an image, with a cloud-init of its own
    when given, and start it. Checked before any request"""
    profiles = [profiles] if isinstance(profiles, str) else profiles
    if not isinstance(profiles, list) or not 1 <= len(profiles) <= PROFILES_MAX:
        return refused("the profiles: one to %d names" % PROFILES_MAX)
    bad = name_refused(name, "the machine name") or cloud_init_refused(cloud_init)
    for p in profiles:
        bad = bad or name_refused(p, "the profile name")
    if bad:
        return bad
    if kind not in TYPES:
        return refused("the type: %s" % " or ".join(TYPES))
    source = _source(image)
    if source is None:
        return refused("the image: a fingerprint of 12 to 64 hex characters, an alias, or images:ALIAS")
    body = {"name": name, "type": kind, "profiles": profiles, "source": source, "start": True}
    if cloud_init.strip():
        body["config"] = {CLOUD_INIT: cloud_init}
    if kind == "virtual-machine":
        # a virtual machine of the public cloud images found no cloud-init data, and so no network, without Incus's
        # config drive (seen on Incus 6.0.4 with images:debian/13/cloud)
        body["devices"] = {"cloud-init": {"type": "disk", "source": "cloud-init:config"}}
    return finished(home, settings, call(home, settings, "POST", "/1.0/instances", body))


def profile_save(home, settings, name, description, cloud_init):
    """a profile with this description and cloud-init: a new one made, one there is changed in these two only (its
    devices and its other keys kept). Checked before any request"""
    bad = name_refused(name, "the profile name") or cloud_init_refused(cloud_init)
    if bad:
        return bad
    if not isinstance(description, str) or len(description) > ERR_MAX or "\n" in description:
        return refused("the description: one line, up to %d characters" % ERR_MAX)
    got = call(home, settings, "GET", "/1.0/profiles/%s" % name)
    if not got["ok"] and got.get("status") != 404:
        return got
    old = got["data"] if got["ok"] and isinstance(got["data"], dict) else {}
    config = dict(old.get("config")) if isinstance(old.get("config"), dict) else {}
    config.pop(CLOUD_INIT, None)
    if cloud_init.strip():
        config[CLOUD_INIT] = cloud_init
    body = {"description": description, "config": config,
            "devices": old.get("devices") if isinstance(old.get("devices"), dict) else {}}
    if got["ok"]:
        done = call(home, settings, "PUT", "/1.0/profiles/%s" % name, body)
    else:
        done = call(home, settings, "POST", "/1.0/profiles", dict(body, name=name))
    return {"ok": True, "made": not got["ok"]} if done["ok"] else done


def fingerprint(pem_path):
    """the SHA-256 of a certificate file, as Incus shows it; "" when it cannot be read"""
    try:
        with open(pem_path, encoding="ascii") as f:
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest()
    except (OSError, ValueError):
        return ""


def enroll(home, settings):
    with ENROLL:
        return _enroll(home, settings)


def _enroll(home, settings):
    """a host's certificate files, each made only when missing: the centre's key and certificate for this host, and
    the server's certificate as it is now, pinned from then on (the first contact is trusted: check the fingerprint
    against the server's own). -> {"ok": true, "certificate": the client certificate's text (public), "fingerprint",
    "server_fingerprint", "trust": how the server lets it in}"""
    try:
        url = store.check_incus_url((settings or {}).get("incus_url"))
        d = folder(home, settings)
    except store.Invalid as e:
        return refused(short(str(e)))
    if not url or not (settings or {}).get("incus_host"):
        return refused("a host of the list, with its address")
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    crt, key, server = (os.path.join(d, n) for n in (CLIENT_CRT, CLIENT_KEY, SERVER_CRT))
    if not (os.path.isfile(crt) and os.path.isfile(key)):
        tmp = tempfile.mkdtemp(dir=d)
        try:
            done = subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:secp384r1", "-sha384",
                 "-nodes", "-keyout", os.path.join(tmp, "k"), "-out", os.path.join(tmp, "c"), "-days", "3650",
                 "-subj", "/CN=agent-kit-centre"], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            if done.returncode != 0:
                return {"ok": False, "error": "openssl made no certificate"}
            os.chmod(os.path.join(tmp, "k"), 0o600)
            os.replace(os.path.join(tmp, "k"), key)
            os.replace(os.path.join(tmp, "c"), crt)
        except (OSError, subprocess.SubprocessError):
            return {"ok": False, "error": "openssl is needed to make the certificate, and did not run"}
        finally:
            for n in ("k", "c"):
                if os.path.exists(os.path.join(tmp, n)):
                    os.unlink(os.path.join(tmp, n))
            os.rmdir(tmp)
    if not os.path.isfile(server):
        p = urllib.parse.urlsplit(url)
        try:
            pem = ssl.get_server_certificate((p.hostname, p.port or 8443), timeout=TIMEOUT)
        except (OSError, ValueError):
            return {"ok": False, "error": "the server did not answer with a certificate: check the address"}
        with open(server + ".new", "w", encoding="ascii") as f:
            f.write(pem)
        os.replace(server + ".new", server)
    try:
        with open(crt, encoding="ascii") as f:
            text = f.read()
    except (OSError, ValueError):
        return {"ok": False, "error": "the client certificate could not be read"}
    return {"ok": True, "certificate": text, "fingerprint": fingerprint(crt), "server_fingerprint": fingerprint(server),
            "trust": TRUST.replace("PROJECT", (settings or {}).get("incus_project") or DEFAULT_PROJECT)}


def trusted(home, settings):
    """whether the server lets the centre's certificate in: {"ok": true, "trusted": bool}"""
    got = call(home, settings, "GET", "/1.0")
    if not got["ok"]:
        return got
    return {"ok": True, "trusted": isinstance(got["data"], dict) and got["data"].get("auth") == "trusted"}


def put_file(home, settings, name, path, data):
    """a file written into a machine, owned by root, mode 644"""
    bad = name_refused(name, "the machine name")
    if bad:
        return bad
    got = call(home, settings, "POST", "/1.0/instances/%s/files?%s" % (name, urllib.parse.urlencode({"path": path})),
               raw=data, timeout=LONG, headers={"Content-Type": "application/octet-stream", "X-Incus-type": "file",
                                                "X-Incus-mode": "0644", "X-Incus-uid": "0", "X-Incus-gid": "0"})
    return {"ok": True} if got["ok"] else got


def run(home, settings, name, command, seconds=WAIT, tail=OUT_TAIL, deadline=False):
    """a shell command run in a machine as root, its output recorded: the answer of its operation, which ends with
    "return": its exit code and "output": the end of what it wrote, tail characters of it. With deadline (kit list's
    ask) the whole run, the POST that begins it too, ends by the seconds' end; else each request waits TIMEOUT"""
    bad = name_refused(name, "the machine name")
    if bad:
        return bad
    until = time.monotonic() + seconds
    wait = _left(until) if deadline else TIMEOUT
    if not wait:
        return {"ok": True, "done": False, "operation": "", "progress": ""}
    got = call(home, settings, "POST", "/1.0/instances/%s/exec" % name, {
        "command": ["sh", "-c", command], "wait-for-websocket": False, "record-output": True, "interactive": False},
        timeout=wait)
    return finished(home, settings, got, max(0.0, until - time.monotonic()) if deadline else seconds, tail, deadline)


def run_as_user(home, settings, name, script, seconds=WAIT, tail=OUT_TAIL, deadline=False):
    """a shell script run in a machine as KIT_USER, in its home: the answer of run(). The script holds no single
    quote (it goes inside one pair), and it is the centre's own text, never the asker's."""
    if "'" in script:
        return refused("the script holds a single quote")
    return run(home, settings, name, "id %(u)s >/dev/null 2>&1 || { echo 'no user %(u)s: make the machine with the kit "
               "cloud-init'; exit 3; }; su - %(u)s -c '%(s)s' </dev/null 2>&1" % {"u": KIT_USER, "s": script}, seconds, tail,
               deadline)


def terminal(home, settings, name, remote, conf):
    """the command that runs `remote` (plain words, no quote) in the machine as KIT_USER with this terminal, by the
    Incus client (`incus exec -t`), as kit attach ID that a person then works in; conf: an empty folder of the
    caller's, made the client's folder (INCUS_CONF): links to the centre's certificate and key and to the server's
    pinned certificate, and a config.yml of one remote, "centre", at this Incus and its project. The caller removes
    the folder. -> argv. Raises Failed"""
    bad = name_refused(name, "the machine name") or (refused("the command holds a quote") if "'" in remote else None)
    if bad:
        raise Failed(bad["error"])
    d, have = folder(home, settings), files(home, settings)
    if not all(have.values()):
        raise Failed("the centre's certificate for this Incus is not there: add it on the host's page first")
    try:   # as call() checks them: the address and the project go into the client's config.yml
        url = store.check_incus_url((settings or {}).get("incus_url"))
        project = store.check_incus_project((settings or {}).get("incus_project")) or DEFAULT_PROJECT
    except store.Invalid as e:
        raise Failed(short(str(e)))
    if not url:
        raise Failed(NOT_SET)
    try:
        os.makedirs(os.path.join(conf, "servercerts"), mode=0o700)
        for n, at in ((CLIENT_CRT, "client.crt"), (CLIENT_KEY, "client.key"), (SERVER_CRT, os.path.join("servercerts", "centre.crt"))):
            os.symlink(os.path.join(d, n), os.path.join(conf, at))
        with open(os.path.join(conf, "config.yml"), "w", encoding="utf-8") as f:   # JSON's strings are YAML's too
            f.write("default-remote: centre\nremotes:\n  centre:\n    addr: %s\n    protocol: incus\n    auth_type: tls\n"
                    "    project: %s\n" % (json.dumps(url), json.dumps(project)))
    except OSError as e:
        raise Failed("the Incus client's folder is not made: %s" % (e.strerror or e))
    return ["incus", "exec", "centre:" + name, "-t", "--", "su", "-", KIT_USER, "-c", remote]


def kit_bundle(kit):
    """the centre's own copy of the kit, as a git bundle of its HEAD: bytes. Raises Failed."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "kit.bundle")
        try:
            done = subprocess.run(["git", "-C", kit, "bundle", "create", "-q", path, "HEAD"], stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=LONG)
            if done.returncode != 0 or os.path.getsize(path) > BUNDLE_MAX:
                raise Failed("the kit's copy could not be packed: it is a git clone of up to 200 MB")
            with open(path, "rb") as f:
                return f.read()
        except (OSError, subprocess.SubprocessError):
            raise Failed("the kit's copy could not be packed: git did not run")


def install_kit(home, settings, name, kit):
    """the kit put into a machine made with KIT_CLOUD_INIT and set up there, as KIT_USER: the answer of run(); the
    set-up's exit code is "return" (1 also when only a sign-in is left), its last lines "output". Safe to run again."""
    bad = name_refused(name, "the machine name")
    if bad:
        return bad
    try:
        data = kit_bundle(kit)
    except Failed as e:
        return {"ok": False, "error": short(str(e))}
    put = put_file(home, settings, name, KIT_PATH, data)
    if not put["ok"] and "status" not in put and not put.get("invalid"):
        # a virtual machine takes a file only when its agent is up (seen on Incus 6.0.4: no answer until then)
        put["error"] = "the machine took no file yet; a virtual machine takes one when it is up: ask again (%s)" % put["error"]
    return run(home, settings, name, KIT_INSTALL) if put["ok"] else put
