# Recorded outputs of the Python kit

What `kit start --dry-run` of the Python kit prints, and its exit code, for fixed inputs. The Rust config and plan
are held to these files byte for byte (`openspec/changes/kit-rust/design.md`, R3). Only `--dry-run` is run: no
session, no tmux, no Claude Code.

## Make them

    bash tests/golden/make.sh

The script makes a temp HOME for each case and fake programs (`git`, `tmux`, `curl`, `gh`, and a `claude` that says
`2.1.337 (Claude Code)`) on the PATH, copies the case's `home/` into the HOME, and runs the kit with the case's
`args`. A second run writes the same files, so `git status --short tests/golden` is empty. Only what it writes is
`dry-run/NAME.out`; the inputs are never changed. The one random thing, a session's ID, is fixed by the script.

## A case

- `dry-run/NAME/args`: the words after `kit`, one per line.
- `dry-run/NAME/home/`: the files of the temp HOME: `.config/agent-kit/config.json` (none: the kit's first run),
  the project folder `web/`, and any fixture of a case (a role file). The content of the agents and plugins is the
  repository's own `content/`, so a change there changes the outputs: run the script and read the diff.
- `dry-run/NAME.out`: what it printed, in three parts:

      == stdout ==
      ...
      == stderr ==
      ...
      exit: N

  The last line is the exit code.

The cases: `role-*` (each agent of `content/agents/`), `key-*` (the model, the effort, `--compact`, `--agent`,
`--plugin`, `--new`, and refused keys), `project-*` (the project's fields over an agent's, `project_config` false,
a project not in the config, a clone), `config-*` (a broken config, a newer one, versions 1 and 4, none), `engine-*`,
`agent-in-config`, `plain` and `first-run`.

## The marks

A value that is not the same on every machine or run is replaced, in stdout and stderr:

| Mark | Is |
|---|---|
| `<HOME>` | the path of the temp HOME |
| `<KIT>` | the path of the kit's repository |
| `<PYTHON>` | the path of the Python program that runs the kit (in the tmux words) |
| `<ID>` | the session's ID (the script fixes it to `zzzz` before the mark) |
| `<TIME>` | a time in ISO form with its zone, as `2026-12-13T10:00:00+00:00` |

None of the present outputs holds a time; the mark is there for a later case that does.

## Not byte for byte

The first line of `config-broken-json.out` ends with the text of Python's JSON reader (`Expecting property name ...`).
A Rust reader says its own words: a test compares that line up to the position (`line 2, column 1`) and the exit code.
