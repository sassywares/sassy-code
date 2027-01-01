"""The command line behind `main <noun> <verb>`: run one command, print it.

Goal and slice commands go through the dispatcher in `panel.commands` and read
`goals.json` only; `list` is the one command that loads transcripts. Nothing
here needs tmux or a running panel. A success is one line (or, with `--json`,
one object) on stdout; a refusal is one line on stderr and exit status 1.
"""
from __future__ import annotations

import contextlib
import json
import sys

from panel import commands as _commands, core, goals as _goals, rows as _rows
from panel import state as _state, status as _status
from panel.core import Goal, Group, Session

USAGE = "use `list`, or `goal` / `slice` with create, rename, done or reopen"


def default_project(caller: str) -> str | None:
    """The project a command acts on when no `--project` is given."""
    return caller or None


def _node_json(node: Goal | None) -> dict | None:
    if node is None:
        return None
    return {"id": node.id, "name": node.name, "done": node.done}


def result_json(result: _commands.Result) -> dict:
    return {
        "ok": True,
        "action": result.action,
        "changed": result.changed,
        "project": result.project,
        "goal": _node_json(result.goal),
        "slice": _node_json(result.slice),
    }


def result_line(result: _commands.Result) -> str:
    noun, verb = result.action.split()
    node = result.node
    named = f'{noun} "{node.name}"'
    inside = (
        f' in goal "{result.goal.name}" ({result.goal.id})'
        if result.slice else ""
    )
    if not result.changed:
        state = {"done": "already done", "reopen": "already open"}.get(
            verb, "already named that"
        )
        return f"no change: {named} ({node.id}){inside} is {state}"
    if verb == "rename":
        return f'renamed {noun} to "{node.name}" ({node.id}){inside}'
    word = {
        "create": "created", "done": "marked done", "reopen": "reopened",
    }[verb]
    line = f"{word} {named} ({node.id}){inside}"
    if verb == "create":
        line += f" in project {result.project}"
    return line


def _load_projects(project: str | None) -> list[Group]:
    """Every project with sessions or goals; only *project* unless it is None.

    Transcripts are all parsed either way: a session's project is read from its
    file, not from the store's directory names.
    """
    index = _commands.load_index()
    groups = {g.cwd: g for g in _status.load_groups()}
    for cwd, goals in index.items():
        if goals and cwd not in groups:
            groups[cwd] = Group(cwd)
    if project is not None:
        groups = {project: groups.get(project) or Group(project)}
    result = list(groups.values())
    _goals.attach_goals(result)
    return result


def _session_json(s: Session) -> dict:
    return {
        "id": s.id, "title": s.title, "status": s.status,
        "harness": s.harness, "last_active": s.last_ts,
    }


def project_json(g: Group) -> dict:
    """One project's goals, slices and sessions, in the panel's order."""
    children, _ = _goals.goal_tree(g)

    def node(goal: Goal, top: bool) -> dict:
        items = _rows.goal_child_items(g, goal, children)
        out = _node_json(goal)
        out["sessions"] = [
            _session_json(item) for _, kind, item, _ in items
            if kind == "session"
        ]
        if top:
            out["slices"] = [
                node(item, False) for _, kind, item, _ in items
                if kind != "session"
            ]
        return out

    ranked = _rows.recency_top([], _rows.top_goal_rows(g, children))
    members = _rows.goal_member_ids(g)
    return {
        "project": g.cwd,
        "goals": [node(item, True) for _, _, item, _ in ranked],
        "sessions": [
            _session_json(s) for s in g.sessions if s.id not in members
        ],
    }


def tree_lines(project: dict) -> list[str]:
    def session(s: dict, indent: str) -> str:
        return (f"{indent}{core.STATUS[s['status']][0]} {s['title'][:60]}  "
                f"[{s['status']}] [{s['harness']}]  {s['id']}")

    def node(goal: dict, indent: str) -> list[str]:
        mark = "✓" if goal["done"] else "▾"
        out = [f"{indent}{mark} {goal['name']}  {goal['id']}"]
        for child in goal.get("slices", []):
            out.extend(node(child, indent + "  "))
        out.extend(session(s, indent + "  ") for s in goal["sessions"])
        return out

    out = [project["project"]]
    for goal in project["goals"]:
        out.extend(node(goal, "  "))
    out.extend(session(s, "  ") for s in project["sessions"])
    if len(out) == 1:
        out.append("  (nothing here)")
    return out


def _list(options: dict, words: list[str], caller: str) -> str:
    if len(words) > 1:
        raise _commands.CommandError(f"unexpected words: {' '.join(words[1:])}")
    extra = sorted(set(options) - {"all", "json", "project"})
    if extra:
        raise _commands.CommandError(f"list takes no --{extra[0]}")
    if "all" in options and "project" in options:
        raise _commands.CommandError("list takes --all or --project, not both")
    project = None
    if "all" not in options:
        project = default_project(caller)
        if "project" in options:
            project = _commands.resolve_project(
                options["project"], caller or None
            )
        if project is None:
            raise _commands.CommandError("no project; pass --project or --all")
    projects = [project_json(g) for g in _load_projects(project)]
    if "json" in options:
        return json.dumps(
            {"ok": True, "action": "list", "changed": False,
             "projects": projects},
            ensure_ascii=False,
        )
    return "\n".join(line for p in projects for line in tree_lines(p))


def _refuse(message: str, action: str, as_json: bool) -> int:
    if as_json:
        message = json.dumps(
            {"ok": False, "action": action, "changed": False,
             "error": message},
            ensure_ascii=False,
        )
    print(message, file=sys.stderr)
    return 1


def _run_command(
    options: dict, words: list[str], caller: str
) -> tuple[str, str]:
    """(output, refusal) of one command line; exactly one is set."""
    if words[0] == "list":
        return _list(options, words, caller), ""
    command = _commands.command_from_words(words)
    if command.noun not in ("goal", "slice"):
        raise _commands.CommandError(f"{_commands.unknown(command)}; {USAGE}")
    # `--project` is resolved by the dispatcher, against the caller.
    context = _commands.Context(
        default_project(caller), prompt=False, base=caller or None
    )
    result = _commands.execute(command, options, context)
    if not result.ok:
        return "", result.message
    if "json" in options:
        return json.dumps(result_json(result), ensure_ascii=False), ""
    return result_line(result), ""


def run(argv: list[str], caller: str) -> int:
    """Run one command line; *caller* is the directory it was typed in."""
    # Whatever the locale or a name's bytes, printing must not raise: the
    # change is already written by then.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    end = argv.index("--") if "--" in argv else len(argv)
    as_json = "--json" in argv[:end]
    action = ""
    try:
        options, words = _commands.split_argv(argv)
        if not words:
            raise _commands.CommandError(f"no command; {USAGE}")
        action = " ".join(words[:1] if words[0] == "list" else words[:2])
        output, refusal = _run_command(options, words, caller)
    except (_commands.CommandError, _state.GoalError) as e:
        return _refuse(str(e), action, as_json)
    except OSError as e:
        return _refuse(f"could not read: {e.strerror or e}", action, as_json)
    if refusal:
        return _refuse(refusal, action, as_json)
    try:
        print(output, flush=True)
    except OSError as e:
        with contextlib.suppress(OSError):
            print(f"could not write output: {e.strerror or e}", file=sys.stderr)
        # Drop the unflushed text so interpreter exit does not retry it.
        with contextlib.suppress(OSError):
            sys.stdout.close()
        return 1
    return 0
