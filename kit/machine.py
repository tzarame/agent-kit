"""machine.py - kit setup-files, which install/setup.sh runs after the packages: the set-up's files of the user. The
command ~/.local/bin/kit, the user's unit that runs kit autostart when the machine starts, with the link that enables
it, the line of ~/.bashrc that puts ~/.local/bin on the PATH, the first config, the marks of
Claude Code's first run in ~/.claude.json, and the user's fields of the config in ~/.claude/settings.json; the user's
copy of the config is brought to the kit's version (config.upgrade). The other
keys of a file are kept. A file is written only when it changes, whole, as a new file moved into place (~/.bashrc:
the line added at its end), and each change goes to kit.log whole. A dry run prints what it would do and changes
nothing."""
import json, os

from kit import config, plan
from kit.io import why

OLD_COMMAND = ".before-link"   # the command a set-up before bin/kit wrote, kept beside the link
BASHRC_MARK = "# agent-kit: ~/.local/bin"
BASHRC = """
%s holds programs installed without root
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac
""" % BASHRC_MARK
# The unit is the user's own: no root writes or runs a file of the kit. It runs when the user's units start, which is
# the machine's start when the user has linger. The tmux server and its sessions outlive kit autostart (KillMode).
UNIT = """# agent-kit: written by kit setup-files on each set-up; kit autostart: kit/sessions/autostart.py
[Unit]
Description=agent-kit: a session of each project with "autostart": true

[Service]
Type=oneshot
RemainAfterExit=yes
Environment=PATH=%%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart="%s" autostart
TimeoutStartSec=5min
KillMode=process

[Install]
WantedBy=default.target
"""
UNIT_TARGET = "../kit-autostart.service"
# The centre's unit (the change centre-run, decision 3): the user's own too, kept up by systemd, and started by
# install/setup.sh, never here. --wait: at the machine's start Tailscale may not have its address yet.
CENTRE_UNIT = """# agent-kit: written by kit setup-files on each set-up of a control centre; kit setup --no-centre removes it
[Unit]
Description=agent-kit: the control centre

[Service]
Environment=PATH=%%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart="%s" centre --wait 120
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""
CENTRE_TARGET = "../kit-centre.service"
OLD_UNIT = (".config", "systemd", "user", "default.target.wants", "agent-kit-autostart.service")
USAGE = "usage: kit setup-files [--dry-run] [--prepare] [--centre | --no-centre]"
NOT_DONE = 3            # the exit code when the files are set and an edit is left to the owner (left)
REMOVE_USAGE = "usage: kit setup --remove [--dry-run]"


def unit_text(command):
    return UNIT % command.replace("%", "%%")


def first_run(state, version):
    """the keys of ~/.claude.json that mark Claude Code's first-run screens done; the theme only when there is none.
    Once they are done the file is left: Claude Code moves its own version mark, and the file holds the account"""
    if state.get("hasCompletedOnboarding") is True and isinstance(state.get("lastOnboardingVersion"), str):
        return {}
    want = {"hasCompletedOnboarding": True, "lastOnboardingVersion": version}
    if "theme" not in state:
        want["theme"] = "dark"
    return want


def user_settings(fields):
    """the keys of ~/.claude/settings.json that the user's fields give"""
    return {} if fields["claude_ai_connectors"] else {"disableClaudeAiConnectors": True}


OLD_USER_KEYS = {"disableClaudeAiConnectors": True}   # set by kit releases before config version 4


def changed(doc, want):
    """the keys of want that doc does not have with the same value and type"""
    return {k: v for k, v in want.items() if not (k in doc and doc[k] == v and type(doc[k]) is type(v))}


def hint(want):
    return ", ".join('"%s": %s' % (k, json.dumps(v)) for k, v in want.items())


class Run:
    """one kit setup-files: the changes done, or with dry those it would do"""

    def __init__(self, io, dry, name="kit setup-files"):
        self.io, self.dry, self.done, self.name = io, dry, [], name

    def change(self, change, do, said):
        """the change done by do, and said; with dry only printed. do returns False when there was nothing to do"""
        if self.dry:
            self.io.err.write("%s --dry-run: would %s\n" % (self.name, json.dumps(change, ensure_ascii=False)))
        elif do() is not False:
            self.done.append(change)
            self.io.out.write("%s: %s\n" % (self.name, said))

    def keys(self, path, want_of, note=None):
        """the keys want_of(the file's object) gives, set in the JSON file at path, the other keys and the mode kept;
        a file that is not a JSON object is left as it is, with a hint to set them by hand. The log has the keys set,
        and the file whole only without a note"""
        text = self.io.read(path)
        try:
            doc = {} if text is None else json.loads(text)
            if not isinstance(doc, dict):
                raise ValueError("%s is not a JSON object" % path)
        except ValueError as e:
            what = str(e) if str(e).startswith(path) else "%s is not plain JSON" % path
            self.io.err.write("kit setup-files: %s; left as it is. Set by hand: %s\n" % (what, hint(want_of({}))))
            return
        want = changed(doc, want_of(doc))
        if not want:
            return
        new = dict(doc, **want)
        change = {"set": want, "in": path, "content": note or plan.shown(new)}
        self.change(change, lambda: self.io.put(path, json.dumps(new, indent=2, ensure_ascii=False) + "\n"),
                    "set in %s: %s" % (path, ", ".join(want)))

    def drop(self, path, old):
        """the keys of old that the JSON file at path holds with the same value and type, taken out, the others kept;
        a file missing or not a JSON object is left"""
        text = self.io.read(path)
        try:
            doc = {} if text is None else json.loads(text)
        except ValueError:
            return
        if not isinstance(doc, dict):
            return
        gone = [k for k, v in old.items() if k in doc and doc[k] == v and type(doc[k]) is type(v)]
        if not gone:
            return
        new = {k: v for k, v in doc.items() if k not in gone}
        change = {"unset": gone, "in": path, "content": plan.shown(new)}
        self.change(change, lambda: self.io.put(path, json.dumps(new, indent=2, ensure_ascii=False) + "\n"),
                    "took out of %s: %s" % (path, ", ".join(gone)))


def _command(io, run):
    """the command kit: a link to the clone's bin/kit; a file there before is kept as kit.before-link"""
    if os.path.islink(io.command) and os.readlink(io.command) == io.entry:
        pass
    else:
        def do():
            if os.path.lexists(io.command) and not os.path.islink(io.command):
                keep = io.command + OLD_COMMAND
                if not os.path.lexists(keep):
                    os.rename(io.command, keep)
            if os.path.lexists(io.command):
                os.remove(io.command)
            io.link(io.command, io.entry)
        run.change({"link": io.command, "to": io.entry}, do, "the command %s: a link to %s" % (io.command, io.entry))
    if BASHRC_MARK not in (io.read(io.bashrc) or ""):
        run.change({"append": io.bashrc, "content": BASHRC}, lambda: io.append(io.bashrc, BASHRC),
                   "added to %s: ~/.local/bin on the PATH of new shells" % io.bashrc)


def _unit(io, run):
    """the autostart's unit and its link; systemctl is not called, and the field autostart turns it off"""
    text = unit_text(io.command)
    if io.read(io.unit) != text:
        run.change({"write": io.unit, "content": text}, lambda: io.put(io.unit, text, 0o644),
                   "wrote the autostart's unit %s" % io.unit)
    if not io.exists(io.unit_link):
        run.change({"link": io.unit_link, "to": UNIT_TARGET}, lambda: io.link(io.unit_link, UNIT_TARGET),
                   "enabled the autostart's unit: it runs kit autostart when the machine starts")
    name, linger = io.linger()
    if not linger:
        run.change({"linger": name, "by": "loginctl enable-linger"},
                   lambda: io.enable_linger() == 0 and io.linger()[1] or False,
                   "linger set for %s: the autostart runs when the machine starts" % name)
        linger = not run.dry and io.linger()[1]
    if not linger:
        io.err.write("kit setup-files: the autostart waits for a login of %s: the user's units start with the "
                     "machine only with linger. As root: loginctl enable-linger %s\n" % (name, name))
    if io.exists(os.path.join(io.home, *OLD_UNIT)):
        io.err.write("kit setup-files: the old kit's unit of the autostart is enabled too; turn it off: "
                     "systemctl --user disable agent-kit-autostart\n")


def _config(io, run, kit, has_config):
    """the first config, or the copy brought to the kit's version"""
    if not has_config:
        run.change({"copy": config.DEFAULTS, "to": io.config, "content": plan.shown(kit)},
                   lambda: config.first_config(io.config), "copied the first config to %s" % io.config)
        return
    moves = config.migrate(config.read_json(io.config), kit)[1]
    if moves:
        keep = config.KEPT % (io.config, moves[0]["version"])
        run.change({"migrate": io.config, "keep": keep, "changes": plan.shown(moves)},
                   lambda: config.upgrade(io.config, kit) != [],
                   "brought %s to the kit's version %d; the old one is %s" % (io.config, moves[0]["to"], keep))


def _centre(io, run):
    """this machine the control centre: the user's field centre true in the config (past-sessions, decision 8), the
    other fields kept; the log has the field set, not the config"""
    def want(doc):
        user = doc.get("user") if isinstance(doc.get("user"), dict) else {}
        return {} if user.get("centre") is True else {"user": dict(user, centre=True)}
    run.keys(io.config, want, "the user's field centre set to true, the other fields kept")


def _centre_unit(io, run):
    """the centre's unit and its link, written anew when the text differs; the linger is the autostart unit's step"""
    text = CENTRE_UNIT % io.command.replace("%", "%%")
    if io.read(io.centre_unit) != text:
        run.change({"write": io.centre_unit, "content": text}, lambda: io.put(io.centre_unit, text, 0o644),
                   "wrote the control centre's unit %s" % io.centre_unit)
    if not io.exists(io.centre_unit_link):
        run.change({"link": io.centre_unit_link, "to": CENTRE_TARGET},
                   lambda: io.link(io.centre_unit_link, CENTRE_TARGET),
                   "enabled the control centre's unit: it runs kit centre from the machine's start")


def _no_centre(io, run):
    """the centre taken off: its link and its unit removed, the user's field centre false; the centre's own folder
    (its key, its hosts and their keys) is the owner's and is kept"""
    for path, what in ((io.centre_unit_link, "the control centre's link"), (io.centre_unit, "the control centre's unit")):
        if io.exists(path):
            run.change({"removed": path}, lambda path=path: io.remove(path), "removed %s %s" % (what, path))

    def want(doc):
        user = doc.get("user") if isinstance(doc.get("user"), dict) else {}
        return {"user": dict(user, centre=False)} if user.get("centre") is True else {}
    run.keys(io.config, want, "the user's field centre set to false, the other fields kept")


def _claude(io, run, fields):
    """the keys of Claude Code's two files, the others kept"""
    version = io.claude_version()
    if version is None:
        io.err.write("kit setup-files: Claude Code does not answer; its first-run screens are left as they are\n")
    else:
        # ~/.claude.json holds the account: the log has only the keys set
        run.keys(io.claude_state, lambda doc: first_run(doc, version), "the other keys kept")
    if user_settings(fields):
        run.keys(io.claude_settings, lambda doc: user_settings(fields))
    else:
        run.drop(io.claude_settings, OLD_USER_KEYS)


def left(io):
    """the edits the set-up leaves to the owner: each agent's description a start reads (io.agent_files, the
    machine's own among them) that holds a field that is gone, in the words of the start's refusal
    (config._fields). The file is the owner's and is not changed; a start of that agent is refused until it is
    mended. A file that cannot be read is the start's to name"""
    out = []
    for _, path in sorted(io.agent_files().items()):
        try:
            doc = config.read_json(path)
        except config.ConfigError:
            continue
        out += ["%s.%s is gone: %s" % (path, k, config.GONE[k]) for k in sorted(set(doc) & set(config.GONE))]
    return out


def setup_log(io, args):
    """kit setup-log WORDS: one change of install/setup.sh, added to kit.log; a secret is never in the words"""
    try:
        io.log({"command": "setup", "change": " ".join(args)})
    except OSError as e:
        io.err.write("kit setup-log: %s\n" % why(e))
        return 1
    return 0


def setup_files(io, args):
    wrong = [a for a in args if a not in ("--dry-run", "--prepare", "--centre", "--no-centre")]
    if wrong:
        io.err.write("kit setup-files: unknown option %s\n%s\n" % (wrong[0], USAGE))
        return 2
    if "--centre" in args and "--no-centre" in args:
        io.err.write("kit setup-files: --centre and --no-centre together: one of them\n%s\n" % USAGE)
        return 2
    run = Run(io, "--dry-run" in args)
    record, rc = {"command": "setup-files"}, 0
    try:
        kit = config.defaults()
        has_config = io.read(io.config) is not None
        user = config.read(io.config, kit)[0] if has_config else kit
        fields = config.user_fields(kit, user)
        if "--prepare" not in args:   # without installation: no command kit, no line of ~/.bashrc, no unit
            _command(io, run)
            _unit(io, run)
        _config(io, run, kit, has_config)
        if "--centre" in args:
            _centre(io, run)
        if "--no-centre" in args:
            _no_centre(io, run)
        elif "--prepare" not in args and ("--centre" in args or user.get("user", {}).get("centre") is True):
            _centre_unit(io, run)   # on each set-up of a centre, so an update brings a changed unit
        _claude(io, run, fields)
        for edit in left(io):
            # a step not done: install/setup.sh puts each such line in its summary
            io.err.write("kit setup-files: not done: %s\n" % edit)
            record.setdefault("left", []).append(edit)
            rc = NOT_DONE
    except config.ConfigError as e:
        record["error"] = "kit setup-files: %s" % e
        io.err.write(record["error"] + "\n")
        return 2
    except OSError as e:
        record["error"] = "kit setup-files: %s" % why(e)
        io.err.write(record["error"] + "\n")
        return 1
    finally:
        record["changes"] = run.done
        if not run.dry and (run.done or "error" in record or "left" in record):
            io.log(record)
    return rc


def remove(io, args, sessions):
    """kit setup --remove: the kit's running sessions stopped, each named, then the three parts of installation taken
    away: the command kit (a link to a bin/kit), the PATH line of ~/.bashrc, the autostart's unit and its link. The
    config, the sign-ins, the conversations, the packages and Claude Code are kept; linger is the user's and is kept.
    sessions(io) gives [(ID, project)] of the kit's running sessions"""
    wrong = [a for a in args if a not in ("--remove", "--dry-run")]
    if wrong:
        io.err.write("kit setup: unknown option %s with --remove\n%s\n" % (wrong[0], REMOVE_USAGE))
        return 2
    run = Run(io, "--dry-run" in args, "kit setup --remove")
    record = {"command": "setup --remove"}
    try:
        for sid, name in sessions(io):
            def stop(sid=sid):
                rc, _, err = io.tmux(["kill-session", "-t", "=" + sid])
                if rc != 0 and io.has_session(sid):     # gone meanwhile: stopped all the same
                    raise OSError("tmux kill-session %s: %s" % (sid, err.strip()))
                for path in (io.session_file(sid), io.mcp_file(sid)):
                    io.remove(path)
            run.change({"stopped": sid, "project": name}, stop,
                       "stopped the session %s of %s; its conversation is kept: kit start %s continues it"
                       % (sid, name, name))
        if os.path.islink(io.command) and os.readlink(io.command).endswith(os.path.join("bin", "kit")):
            run.change({"removed": io.command}, lambda: io.remove(io.command), "removed the command %s" % io.command)
        text = io.read(io.bashrc) or ""
        if BASHRC in text:
            new = text.replace(BASHRC, "", 1)
            run.change({"removed": BASHRC, "from": io.bashrc}, lambda: io.put(io.bashrc, new),
                       "removed the kit's PATH line from %s" % io.bashrc)
        for path, what in ((io.centre_unit_link, "the control centre's link"),
                           (io.centre_unit, "the control centre's unit"),
                           (io.unit_link, "the autostart's link"), (io.unit, "the autostart's unit"),
                           (os.path.join(io.home, *OLD_UNIT), "the old kit's autostart link")):
            if io.exists(path):
                run.change({"removed": path}, lambda path=path: io.remove(path), "removed %s %s" % (what, path))
    except OSError as e:
        record["error"] = "kit setup --remove: %s" % why(e)
        io.err.write(record["error"] + "\n")
        return 1
    finally:
        record["changes"] = run.done
        if not run.dry and (run.done or "error" in record):
            io.log(record)
    if not run.dry and any(c.get("removed") == io.centre_unit for c in run.done):
        io.out.write("kit setup --remove: a control centre that runs is stopped with: "
                     "systemctl --user stop kit-centre\n")
    if not run.dry and run.done:
        io.out.write("kit setup --remove: the user's systemd reads the change at the next login, or now with: "
                     "systemctl --user daemon-reload\n")
    if not run.dry:
        io.out.write("kit setup --remove: %s; kept: the config, the sign-ins, the conversations, the packages and "
                     "Claude Code. Without installation: %s start PROJECT\n"
                     % ("done" if run.done else "nothing of installation was there", io.entry))
    return 0
