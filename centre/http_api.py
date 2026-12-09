"""http_api.py - the centre's API under /api/v1 and its page, JSON in and out. The logic is in Api: it reads the
settings (store), finds the machines (find) and calls the dashboards (remote). Access is the dashboard's own rules,
imported from ../dashboard/access.py. Every path but hello goes through access.decide first. /mcp is the MCP server
(mcp.py): the same network rules, then always one of its own keys, never the centre's."""
import json, os, platform, re, secrets, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(HERE, "..", "dashboard"))   # appended, so this folder's modules win
import access, agents, find, incus, mcp, reach, remote, repo, ssh_add, store, survey   # noqa: E402

API = "/api/v1"
MCP = "/mcp"
CENTRE_API = 1
MAX_BODY = 1024 * 1024
SURVEY_AT_ONCE = 8
JOBS_MAX = 20   # the SSH adds kept in memory; the oldest is dropped
ROUTES = [
    ("GET", r"/state", "r_state"),
    ("POST", r"/machines", "r_machine_add"),
    ("PUT", r"/machines/([^/]+)", "r_machine_change"),
    ("DELETE", r"/machines/([^/]+)", "r_machine_delete"),
    ("GET", r"/groups", "r_groups"),
    ("PUT", r"/groups", "r_groups_save"),
    ("GET", r"/settings", "r_settings"),
    ("PUT", r"/settings", "r_settings_save"),
    ("POST", r"/repo/save", "r_repo_save"),
    ("POST", r"/repo/load", "r_repo_load"),
    ("GET", r"/ssh/key", "r_ssh_key"),
    ("POST", r"/machines/ssh", "r_ssh_add"),
    ("GET", r"/machines/ssh/([0-9a-f]{16})", "r_ssh_job"),
    ("GET", r"/survey", "r_survey"),
    ("POST", r"/survey", "r_survey_run"),
    ("GET", r"/hosts", "r_hosts"),
    ("POST", r"/hosts", "r_host_add"),
    ("GET", r"/hosts/([^/]+)", "r_host"),
    ("DELETE", r"/hosts/([^/]+)", "r_host_delete"),
    ("POST", r"/hosts/([^/]+)/kit", "r_host_kit"),
    ("GET", r"/hosts/([^/]+)/kit/([0-9a-f]{16})", "r_host_kit_job"),
    ("GET", r"/hosts/([^/]+)/agents", "r_host_agents"),
    ("POST", r"/hosts/([^/]+)/agents", "r_host_agent_start"),
    ("DELETE", r"/hosts/([^/]+)/agents/([^/]+)", "r_host_agent_stop"),
    ("POST", r"/hosts/([^/]+)/agents/([^/]+)/restart", "r_host_agent_restart"),
    ("GET", r"/hosts/([^/]+)/agents/([^/]+)/chat(?:/([^/]+))?", "r_host_agent_chat"),
    ("POST", r"/hosts/([^/]+)/agents/([^/]+)/say", "r_host_agent_say"),
    ("GET", r"/hosts/([^/]+)/tasks", "r_host_tasks"),
    ("POST", r"/hosts/([^/]+)/tasks", "r_host_task"),
    ("POST", r"/hosts/([^/]+)/tasks/(answer|run|issues|boxes|give|drop)", "r_host_task"),
    ("GET", r"/hosts/([^/]+)/tasks/([^/]+)/([0-9]{1,9})", "r_host_task_show"),
    ("GET", r"/hosts/([^/]+)/autostart", "r_host_autostart"),
    ("POST", r"/hosts/([^/]+)/autostart", "r_host_autostart_set"),
    ("POST", r"/hosts/([^/]+)/autostart/run", "r_host_autostart_run"),
    ("GET", r"/incus", "r_incus"),
    ("GET", r"/incus/instances/([^/]+)/agents", "r_incus_agents"),
    ("POST", r"/incus/instances/([^/]+)/agents", "r_incus_agent_start"),
    ("DELETE", r"/incus/instances/([^/]+)/agents/([^/]+)", "r_incus_agent_stop"),
    ("POST", r"/incus/instances/([^/]+)/agents/([^/]+)/restart", "r_incus_agent_restart"),
    ("GET", r"/incus/instances/([^/]+)/agents/([^/]+)/chat(?:/([^/]+))?", "r_incus_agent_chat"),
    ("POST", r"/incus/instances/([^/]+)/agents/([^/]+)/say", "r_incus_agent_say"),
    ("GET", r"/incus/instances/([^/]+)/tasks", "r_incus_tasks"),
    ("POST", r"/incus/instances/([^/]+)/tasks", "r_incus_task"),
    ("POST", r"/incus/instances/([^/]+)/tasks/(answer|run|issues|boxes|give|drop)", "r_incus_task"),
    ("GET", r"/incus/instances/([^/]+)/tasks/([^/]+)/([0-9]{1,9})", "r_incus_task_show"),
    ("GET", r"/incus/instances/([^/]+)/autostart", "r_incus_autostart"),
    ("POST", r"/incus/instances/([^/]+)/autostart", "r_incus_autostart_set"),
    ("POST", r"/incus/instances/([^/]+)/autostart/run", "r_incus_autostart_run"),
    ("GET", r"/incus/instances", "r_incus_instances"),
    ("GET", r"/incus/profiles", "r_incus_profiles"),
    ("GET", r"/incus/images", "r_incus_images"),
    ("POST", r"/incus/instances", "r_incus_create"),
    ("PUT", r"/incus/profiles/([^/]+)", "r_incus_profile"),
    ("GET", r"/incus/operations/([^/]+)", "r_incus_operation"),
    ("POST", r"/incus/instances/([^/]+)/(start|stop)", "r_incus_state"),
    ("POST", r"/incus/instances/([^/]+)/kit", "r_incus_kit"),
]
PASS = r"/machines/([^/]+)(/api/v1(?:/.*)?)"
HOST = r"/hosts/([^/]+)(/incus(?:/.*)?)"   # the Incus paths, asked of one host of the list


class BadBody(ValueError):
    pass


def _json(body):
    """the body as JSON, None when empty"""
    if not body.strip():
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise BadBody("the body is not JSON")


def _object(body):
    data = _json(body)
    if not isinstance(data, dict):
        raise BadBody("the body is not a JSON object")
    return data


def version_key(text):
    """(tag numbers, commits after the tag) of "v0.12" or "v0.12-3-gabc1234[-dirty]"; None for any other text"""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)(?:-(\d+)-g[0-9a-f]+)?(?:-dirty)?", str(text))
    if not m:
        return None
    return (tuple(int(x) for x in m.group(1).split(".")), int(m.group(2) or 0))


def older(hello, centre_version):
    """a dashboard is older when its api number or its version is lower than the centre's"""
    api = hello.get("api")
    if isinstance(api, int) and api < CENTRE_API:
        return True
    mine, theirs = version_key(hello.get("version")), version_key(centre_version)
    return mine is not None and theirs is not None and mine < theirs


def answer_error(status, obj):
    if isinstance(obj, dict) and isinstance(obj.get("error"), str):
        return obj["error"]
    return "the dashboard answered %d" % status


class Api:
    """what the routes need: the home folder (settings in .config/agent-kit/centre), the key, the port, the version,
    the page."""

    def __init__(self, home, key, cfg, version, page):
        self.key, self.cfg, self.version, self.page = key, cfg, version, page
        self.home = home
        self.tailnet = access.Tailnet()
        self.store = store.Store(os.path.join(home, ".config", "agent-kit", "centre"))
        try:   # the settings' one Incus of before: a host of the list from now on, its files first, then the fields gone
            old, held = self.store.adopt_incus()
            if held and (not old or incus.adopt_old(home, old)):
                self.store.forget_incus()
                sys.stderr.write("centre: the Incus of the settings is %s\n" % (("the host " + old) if old else "dropped: its address was not valid"))
            elif held:
                sys.stderr.write("centre: the certificate files of the settings' Incus were not copied to the host %s; tried again at the next start\n" % old)
        except (OSError, ValueError, store.Invalid) as e:
            sys.stderr.write("centre: the Incus of the settings was not moved to the hosts: %s\n" % incus.short(str(e)))
        self.machine_name = platform.node()
        self.surveys = {}   # address -> the last survey's answer, of the machines that let the centre in
        self.survey_log = []   # the machines that did not, as lines; the newest last
        self.asked = threading.local()   # .host: the Incus settings of the host this request asks, when it names one
        self.jobs, self.jobs_lock = {}, threading.Lock()   # SSH adds: id -> {id, machine, state, steps, error}
        self.mcp = mcp.Server(self.store.dir, self.store, self, version)

    def access_settings(self):
        return {"port": self.cfg["port"], "centres": [], "key": self.key}

    def hello(self):
        return {"kind": "centre", "machine": self.machine_name, "version": self.version, "api": CENTRE_API}

    def dispatch(self, method, path, query, body):
        """-> (status, object). path is the part after /api/v1."""
        self.asked.host = None
        try:
            found = re.fullmatch(PASS, path)
            if found:
                return self.r_pass(method, body, found.group(1), found.group(2), query)
            found = re.fullmatch(HOST, path)
            if found:
                try:
                    h = self.store.host(found.group(1))
                except store.Missing:
                    return 404, {"error": "no such host"}
                if not h.get("provider"):
                    return 400, {"error": "this host holds no machines: it has no provider"}
                self.asked.host = incus.host_settings(h)
                path = found.group(2)
            if self.asked.host is None and re.fullmatch(r"/incus(/.*)?", path):
                return 404, {"error": "an Incus is asked as a host: /hosts/NAME/incus/..."}
            for m, pattern, fn in ROUTES:
                found = re.fullmatch(pattern, path) if m == method else None
                if found:
                    return getattr(self, fn)(body, *found.groups())
        except BadBody as e:
            return 400, {"error": str(e)}
        except store.Invalid as e:
            return 400, {"error": str(e)}
        except store.Missing:
            return 404, {"error": "no such machine"}
        return 404, {"error": "no such path"}

    def _view(self, m):
        """a machine as the browser sees it: never the key, only whether one is kept"""
        return {"name": m["name"], "address": m["address"], "on": m["on"], "added": m["added"],
                "has_key": self.store.key(m["name"]) is not None}

    def _target(self, m):
        return {"name": m["name"], "address": m["address"], "key": self.store.key(m["name"])}

    def _machine_view(self, m):
        """a machine with its dashboard's state, or the error text when it does not answer; an off machine is not asked"""
        view = self._view(m)
        view.update({"version": None, "api": None, "older": False, "state": None, "error": None})
        if not m["on"]:
            return view
        target = self._target(m)
        status, hello = remote.call(target, "GET", API + "/hello")
        if status != 200 or not isinstance(hello, dict) or hello.get("kind") != "dashboard":
            view["error"] = answer_error(status, hello) if status != 200 else "it is not a dashboard"
            return view
        view.update({"version": hello.get("version"), "api": hello.get("api"), "older": older(hello, self.version)})
        status, state = remote.call(target, "GET", API + "/state")
        if status != 200:
            view["error"] = answer_error(status, state)
        else:
            view["state"] = state
        return view

    def r_state(self, body):
        machines = self.store.machines()
        with ThreadPoolExecutor(max_workers=len(machines) + 1) as pool:
            jobs = [pool.submit(self._machine_view, m) for m in machines]
            seen = pool.submit(find.find, self.cfg["port"])
            views = [j.result() for j in jobs]
            found = seen.result()
        added = {m["address"] for m in machines}
        return 200, {
            "centre": {"machine": self.machine_name, "version": self.version, "api": CENTRE_API},
            "machines": views,
            "groups": self.store.groups(),
            "settings": self.store.settings(),
            "found": [d for d in found["dashboards"] if d["address"] not in added],
            "other_centres": found["centres"],
            "install_cmd": ssh_add.install_command(self.store.settings()),
        }

    def r_machine_add(self, body):
        data = _object(body)
        key = data.get("key")
        if key is not None and not isinstance(key, str):
            raise BadBody("key: text")
        m = self.store.add(data.get("name"), data.get("address"), key or None)
        return 201, self._view(m)

    def r_machine_change(self, body, name):
        data = _object(body)
        if set(data) - {"on", "key", "address"}:
            raise BadBody("only on, key and address can change")
        return 200, self._view(self.store.update(name, data))

    def r_machine_delete(self, body, name):
        self.store.remove(name)
        return 200, {"deleted": name}

    def r_groups(self, body):
        return 200, {"groups": self.store.groups()}

    def r_groups_save(self, body):
        data = _object(body)
        return 200, {"groups": self.store.set_groups(data.get("groups"))}

    def r_settings(self, body):
        return 200, self.store.settings()

    def r_settings_save(self, body):
        return 200, self.store.set_settings(_object(body))

    def _repo_name(self):
        name = self.store.settings()["repo"]
        if not name:
            raise BadBody("no repository is set: name one in the links form")
        return name

    def r_repo_save(self, body):
        name = self._repo_name()
        data = repo.export({"machines": self.store.machines(), "groups": self.store.groups(),
                            "settings": self.store.settings()})
        result = repo.save(name, data)
        return (200 if result["ok"] else 502), result

    def r_repo_load(self, body):
        name = self._repo_name()
        got = repo.load(name)
        if not got["ok"]:
            return 502, got
        result = repo.apply(self.store, got["data"])
        return (200 if result["ok"] else 400), result

    def r_ssh_key(self, body):
        """the centre's public key only; the private key is never sent"""
        try:
            return 200, {"public": ssh_add.ensure_key(self.home)}
        except ssh_add.Failed as e:
            return 502, {"error": str(e)}

    def r_ssh_add(self, body):
        """202 with a job id at once; the install runs in a thread and GET .../machines/ssh/ID says how it goes"""
        data = _object(body)
        name, host, user, password = ssh_add.check_request(self.store, data.get("name"), data.get("address"),
                                                           data.get("user"), data.get("password"))
        job = {"id": secrets.token_hex(8), "machine": name, "state": "running", "steps": [], "error": None}
        with self.jobs_lock:
            self._keep(job)
        threading.Thread(target=self._ssh_job, args=(job, name, host, user, password), daemon=True).start()
        return 202, self._job_view(job)

    def _keep(self, job):
        """a new job in the list (the lock is held); the oldest ended ones leave, a running one never"""
        self.jobs[job["id"]] = job
        for old in [k for k, j in self.jobs.items() if j["state"] != "running"][:max(0, len(self.jobs) - JOBS_MAX)]:
            del self.jobs[old]

    def _ssh_job(self, job, name, host, user, password):
        def progress(item):
            with self.jobs_lock:
                job["steps"].append(item)
        result = ssh_add.run(self.store, self.home, name, host, user, password, progress)
        with self.jobs_lock:
            job["state"] = "done" if result["ok"] else "failed"
            job["error"] = result.get("error")

    def _job_view(self, job):
        with self.jobs_lock:
            return dict(job, steps=list(job["steps"]))

    def r_ssh_job(self, body, job_id):
        job = self.jobs.get(job_id)
        if job is None or "result" in job:   # a kit install's job is read under its host
            return 404, {"error": "no such job"}
        return 200, self._job_view(job)

    def r_survey(self, body):
        """the last survey of each machine, with no call to any machine"""
        with self.jobs_lock:
            return 200, {"machines": list(self.surveys.values()), "log": list(self.survey_log)}

    def r_survey_run(self, body):
        """asks every online machine of the network over SSH what is on it; nothing is changed there. The answer
        lists only the machines that let the centre in; each one that did not is a line of the log (kept here, and
        written to the centre's own output)"""
        members = find.members(find.status())
        settings = self.store.settings()
        with ThreadPoolExecutor(max_workers=max(1, min(SURVEY_AT_ONCE, len(members)))) as pool:
            answers = list(pool.map(lambda m: survey.run(m[1], settings), members))
        seen, lines = survey.split(members, answers, time.time())
        for x in lines:
            sys.stderr.write("survey: %s (%s): %s\n" % (x["name"], x["address"], x["error"]))
        sys.stderr.flush()
        with self.jobs_lock:
            self.surveys = seen
            self.survey_log = (self.survey_log + lines)[-survey.LOG_MAX:]
            log = list(self.survey_log)
        return 200, {"machines": list(seen.values()), "log": log, "asked": len(members)}

    def _incus(self, got, ok_status):
        """an Incus answer as the status: refused input or no address is 400, an Incus failure 502"""
        if got["ok"]:
            return ok_status, got
        return (400 if got.get("invalid") else 502), got

    def _inc(self):
        """the Incus this request asks: the host it names"""
        return self.asked.host

    def _host_view(self, h):
        return dict(h, files=incus.files(self.home, incus.host_settings(h))) if h.get("provider") else dict(h)

    def _host_parts(self, h, live):
        """what a host's page needs beside its record. Of a provider: "enroll" (the centre's certificate and how the
        server lets it in) and "trusted"; of an access: "key" (the centre's public key and where it goes) and
        "reached" (the host's answer, with whether the kit is there). live: ask the host too, not only the files."""
        parts = {"host": self._host_view(h)}
        if h.get("provider"):
            s = incus.host_settings(h)
            parts["enroll"] = incus.enroll(self.home, s)
            if live:
                parts["trusted"] = incus.trusted(self.home, s)
        if h.get("access"):
            parts["key"] = reach.enroll(self.home, h)
            if live:
                parts["reached"] = reach.state(self.home, h)
        return parts

    def r_hosts(self, body):
        return 200, {"hosts": [self._host_view(h) for h in self.store.hosts()], "access": list(store.HOST_ACCESS),
                     "providers": list(store.HOST_PROVIDERS), "kit_cloud_init": incus.KIT_CLOUD_INIT,
                     "agents": agents.known(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))}

    def r_host_add(self, body):
        data = _object(body)
        h = self.store.add_host(data.get("name"), data.get("access", ""), data.get("address", ""), data.get("user", ""),
                                data.get("provider", ""), data.get("url", ""), data.get("project", ""),
                                data.get("port", 0), data.get("jump", ""))
        return 201, self._host_parts(h, False)

    def r_host(self, body, name):
        try:
            return 200, self._host_parts(self.store.host(name), True)
        except store.Missing:
            return 404, {"error": "no such host"}

    def r_host_kit(self, body, name):
        """the kit installed on a host the centre reaches itself: 202 with a job id at once, the install runs in a
        thread and GET .../hosts/NAME/kit/ID says how it went ("result": the answer of reach.install_kit)"""
        try:
            h = self.store.host(name)
        except store.Missing:
            return 404, {"error": "no such host"}
        if not h.get("access"):
            return 400, {"error": "the centre does not reach this host itself: install the kit in one of its machines"}
        job = {"id": secrets.token_hex(8), "machine": name, "state": "running", "steps": [], "error": None, "result": None}
        with self.jobs_lock:
            if any("result" in j and j["machine"] == name and j["state"] == "running" for j in self.jobs.values()):
                return 409, {"error": "an install is running on this host already"}
            self._keep(job)
        threading.Thread(target=self._kit_job, args=(job, h), daemon=True).start()
        return 202, self._job_view(job)

    def _kit_job(self, job, h):
        kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            result = reach.install_kit(self.home, h, kit)
        except Exception as e:   # the job always ends; the error names the kind only
            result = {"ok": False, "error": "the install stopped: %s" % type(e).__name__}
        with self.jobs_lock:
            job["result"] = result
            job["state"] = "done" if result["ok"] and result.get("return") == 0 else "failed"
            job["error"] = result.get("error")

    def r_host_kit_job(self, body, name, job_id):
        job = self.jobs.get(job_id)
        if job is None or job["machine"] != name or "result" not in job:
            return 404, {"error": "no such job"}
        return 200, self._job_view(job)

    def _on_host(self, name):
        """how the kit of a host is asked (agents.py): a function run(script), or the refusal as (status, answer)"""
        try:
            h = self.store.host(name)
        except store.Missing:
            return None, (404, {"error": "no such host"})
        if not h.get("access"):
            return None, (400, {"error": "the centre does not reach this host itself: its agents run in its machines"})
        return (lambda script, tail=incus.OUT_TAIL: reach.run(self.home, h, script, agents.WAIT, tail)), None

    def mcp_hosts(self):
        """the hosts for the MCP tool hosts: each its name, whether the centre reaches it itself, and the machines of
        a host of Incus with their state (or the error of asking them)"""
        out = []
        for h in self.store.hosts():
            if not isinstance(h, dict) or not isinstance(h.get("name"), str):
                continue
            row = {"name": h["name"], "reached": bool(h.get("access")), "incus": bool(h.get("provider"))}
            if h.get("provider"):
                got = incus.instances(self.home, incus.host_settings(h))
                if got["ok"]:
                    row["machines"] = [{"name": i["name"], "status": i["status"]} for i in got["instances"]]
                else:
                    row["error"] = incus.short(got.get("error", ""))
            out.append(row)
        return out

    def mcp_reach(self, host, machine):
        """how an MCP tool asks the kit of a host, or of a machine of a host of Incus, as the page's routes do:
        (run, None), or (None, the refusal's words)"""
        if not isinstance(host, str) or not host:
            return None, "host: the name of one of the centre's hosts (the tool hosts lists them)"
        try:
            h = self.store.host(host)
        except store.Missing:
            return None, "no such host: the tool hosts lists them"
        if machine:
            if not isinstance(machine, str) or not h.get("provider"):
                return None, "this host holds no machines: leave machine out"
            settings = incus.host_settings(h)
            return (lambda script, tail=incus.OUT_TAIL:
                    incus.run_as_user(self.home, settings, machine, script, agents.WAIT, tail)), None
        if not h.get("access"):
            return None, "the centre does not reach this host itself: name one of its machines"
        return (lambda script, tail=incus.OUT_TAIL: reach.run(self.home, h, script, agents.WAIT, tail)), None

    def _in_machine(self, name):
        return lambda script, tail=incus.OUT_TAIL: incus.run_as_user(self.home, self._inc(), name, script, agents.WAIT, tail)

    def _task(self, run, body, what):
        """a task added, a task that asked answered, a project's open tasks worked one after another or no more, the
        open issues of a repository or the unticked boxes of a file taken as tasks, one task given to an agent, one
        dropped"""
        data = _object(body)
        if what == "give":
            return self._incus(agents.give(run, data.get("project"), data.get("id"), data.get("agent")), 200)
        if what == "drop":
            return self._incus(agents.drop(run, data.get("project"), data.get("id")), 200)
        if what == "issues":
            return self._incus(agents.issues(run, data.get("project"), data.get("repo", ""), data.get("label", "")), 200)
        if what == "boxes":
            return self._incus(agents.boxes(run, data.get("project"), data.get("file")), 200)
        if what == "answer":
            return self._incus(agents.answer(run, data.get("project"), data.get("id"), data.get("text")), 200)
        if what == "run":
            return self._incus(agents.work(run, data.get("project"), data.get("agent", "")), 200)
        return self._incus(agents.add(run, data.get("project"), data.get("goal")), 200)

    def r_host_tasks(self, body, name):
        run, no = self._on_host(name)
        return no or self._incus(agents.tasks(run), 200)

    def r_host_task(self, body, name, what="add"):
        run, no = self._on_host(name)
        return no or self._task(run, body, what)

    def r_host_task_show(self, body, name, project, tid):
        run, no = self._on_host(name)
        return no or self._incus(agents.show(run, project, int(tid)), 200)

    def r_incus_task_show(self, body, name, project, tid):
        return self._incus(agents.show(self._in_machine(name), project, int(tid)), 200)

    def r_incus_tasks(self, body, name):
        return self._incus(agents.tasks(self._in_machine(name)), 200)

    def r_incus_task(self, body, name, what="add"):
        return self._task(self._in_machine(name), body, what)

    # which projects start when a machine starts: the kit's autostart there, read, set for one project, run now
    def _autostart_set(self, run, body):
        data = _object(body)
        return self._incus(agents.autostart_set(run, data.get("project"), data.get("autostart")), 200)

    def r_host_autostart(self, body, name):
        run, no = self._on_host(name)
        return no or self._incus(agents.autostarts(run), 200)

    def r_host_autostart_set(self, body, name):
        run, no = self._on_host(name)
        return no or self._autostart_set(run, body)

    def r_host_autostart_run(self, body, name):
        run, no = self._on_host(name)
        return no or self._incus(agents.autostart_run(run), 200)

    def r_incus_autostart(self, body, name):
        return self._incus(agents.autostarts(self._in_machine(name)), 200)

    def r_incus_autostart_set(self, body, name):
        return self._autostart_set(self._in_machine(name), body)

    def r_incus_autostart_run(self, body, name):
        return self._incus(agents.autostart_run(self._in_machine(name)), 200)

    def r_host_agents(self, body, name):
        run, no = self._on_host(name)
        return no or self._incus(agents.sessions(run), 200)

    def r_host_agent_start(self, body, name):
        run, no = self._on_host(name)
        if no:
            return no
        data = _object(body)
        return self._incus(agents.start(run, data.get("project"), data.get("agent", "")), 200)

    def r_host_agent_stop(self, body, name, sid):
        run, no = self._on_host(name)
        return no or self._incus(agents.stop(run, sid), 200)

    def _session(self, run, what, sid, body, after):
        """one session's restart, conversation or message, by agents.py"""
        if what == "restart":
            return self._incus(agents.restart(run, sid), 200)
        if what == "chat":
            return self._incus(agents.chat(run, sid, after or ""), 200)
        return self._incus(agents.say(run, sid, _object(body).get("text")), 200)

    def r_host_agent_restart(self, body, name, sid, what="restart", after=None):
        run, no = self._on_host(name)
        return no or self._session(run, what, sid, body, after)

    def r_host_agent_chat(self, body, name, sid, after):
        return self.r_host_agent_restart(body, name, sid, "chat", after)

    def r_host_agent_say(self, body, name, sid):
        return self.r_host_agent_restart(body, name, sid, "say")

    def r_incus_agent_restart(self, body, name, sid):
        return self._session(self._in_machine(name), "restart", sid, body, None)

    def r_incus_agent_chat(self, body, name, sid, after):
        return self._session(self._in_machine(name), "chat", sid, body, after)

    def r_incus_agent_say(self, body, name, sid):
        return self._session(self._in_machine(name), "say", sid, body, None)

    def r_incus_agents(self, body, name):
        return self._incus(agents.sessions(self._in_machine(name)), 200)

    def r_incus_agent_start(self, body, name):
        data = _object(body)
        return self._incus(agents.start(self._in_machine(name), data.get("project"), data.get("agent", "")), 200)

    def r_incus_agent_stop(self, body, name, sid):
        return self._incus(agents.stop(self._in_machine(name), sid), 200)

    def r_host_delete(self, body, name):
        try:
            self.store.remove_host(name)
        except store.Missing:
            return 404, {"error": "no such host"}
        return 200, {"deleted": name}

    def r_incus(self, body):
        s = self._inc()
        return 200, {"url": s["incus_url"], "project": s["incus_project"] or incus.DEFAULT_PROJECT,
                     "files": incus.files(self.home, s)}

    def r_incus_instances(self, body):
        return self._incus(incus.instances(self.home, self._inc()), 200)

    def r_incus_profiles(self, body):
        return self._incus(incus.profiles(self.home, self._inc()), 200)

    def r_incus_images(self, body):
        return self._incus(incus.images(self.home, self._inc()), 200)

    def r_incus_create(self, body):
        data = _object(body)
        got = incus.create(self.home, self._inc(), data.get("name"),
                           data.get("profiles") if "profiles" in data else data.get("profile"), data.get("image"),
                           data.get("type", incus.TYPES[0]), data.get("cloud_init", ""))
        return self._incus(got, 201)

    def r_incus_profile(self, body, name):
        data = _object(body)
        return self._incus(incus.profile_save(self.home, self._inc(), name, data.get("description", ""),
                                              data.get("cloud_init", "")), 200)

    def r_incus_operation(self, body, op_id):
        return self._incus(incus.operation(self.home, self._inc(), op_id), 200)

    def r_incus_state(self, body, name, action):
        return self._incus(incus.state(self.home, self._inc(), name, action), 200)

    def r_incus_kit(self, body, name):
        """the kit installed in a machine: from the copy this centre runs from"""
        kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return self._incus(incus.install_kit(self.home, self._inc(), name, kit), 200)

    def r_pass(self, method, body, name, rest, query):
        """ANY /machines/NAME/api/v1/...: sent to that machine's dashboard, its status and JSON unchanged"""
        m = self.store.machine(name)
        if m is None:
            return 404, {"error": "no such machine"}
        if not m["on"]:
            return 400, {"error": "the machine is off: turn it on first"}
        path = rest + ("?" + query if query else "")
        return remote.call(self._target(m), method, path, _json(body))


def mcp_admit(api, client, headers):
    """a call of the MCP server let in: the page's network rules with the MCP key in the place of the centre's (from
    a private network the MCP key is the one asked), then the MCP key always, from loopback and Tailscale too.
    (the key's record, 200, "") or (None, status, the refusal), the refusal counted"""
    key = api.mcp.key_of(headers)
    settings = dict(api.access_settings(), key=mcp.bearer(headers) if key else "")
    ok, status, reason = access.decide(client, headers, settings, api.tailnet)
    why = reason
    if ok and key is None:
        ok, status, reason = False, 401, "an MCP key is needed: Authorization: Bearer KEY (centre.py mcp-key)"
        why = "not a key of the server" if mcp.bearer(headers) else "no key"
    if not ok:
        api.mcp.refused_before_key(client, "%d %s" % (status, why))
        return None, status, reason
    return key, 200, ""


def make_handler(api):
    class Handler(BaseHTTPRequestHandler):
        server_version = "agent-kit-centre"
        sys_version = ""

        def log_message(self, fmt, *args):
            return   # no request log: the paths hold the owner's machine names

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_PUT(self):
            self._route("PUT")

        def do_DELETE(self):
            self._route("DELETE")

        def _route(self, method):
            parts = urlsplit(self.path)
            path = parts.path
            if path == API + "/hello" and method == "GET":
                return self._json(200, api.hello())   # the only path with no access check
            if path == MCP:
                return self._mcp(method)
            if path != "/" and not path.startswith(API + "/"):
                return self._json(404, {"error": "no such path"})
            ok, status, reason = access.decide(self.client_address[0], self.headers, api.access_settings(), api.tailnet)
            if not ok:
                return self._json(status, {"error": reason})
            if path == "/":
                if method != "GET":
                    return self._json(405, {"error": "GET only"})
                return self._send(200, api.page, "text/html; charset=utf-8", csp=True)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json(400, {"error": "bad Content-Length"})
            if length > MAX_BODY:
                self.close_connection = True
                return self._json(413, {"error": "the body is over 1 MB"})
            body = self.rfile.read(length) if length > 0 else b""
            status, obj = api.dispatch(method, path[len(API):], parts.query, body)
            self._json(status, obj)

        def _mcp(self, method):
            key, status, reason = mcp_admit(api, self.client_address[0], self.headers)
            if key is None:
                return self._json(status, {"error": reason})
            if method != "POST":
                self.close_connection = True
                return self._send(405, b"", "text/plain", allow="POST")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json(400, {"error": "bad Content-Length"})
            if length > MAX_BODY:
                self.close_connection = True
                return self._json(413, {"error": "the body is over 1 MB"})
            status, obj = api.mcp.post(self.rfile.read(length) if length > 0 else b"", key, self.headers)
            if obj is None:
                return self._send(status, b"", "text/plain")
            self._json(status, obj)

        def _json(self, status, obj):
            self._send(status, json.dumps(obj).encode("utf-8"), "application/json")

        def _send(self, status, raw, ctype, csp=False, allow=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            if allow:
                self.send_header("Allow", allow)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if csp:
                self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                            "script-src 'self' 'unsafe-inline'; connect-src 'self'")
            self.end_headers()
            self.wfile.write(raw)

    return Handler


def serve(bind, port, api):
    httpd = ThreadingHTTPServer((bind, port), make_handler(api))
    httpd.daemon_threads = True
    return httpd
