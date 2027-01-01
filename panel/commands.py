"""The command grammar and its one dispatcher, shared by the `:` prompt and the CLI.

`<noun> <verb> [name words]`, with options anywhere among the words. `--goal`
and `--slice` name a target by name or id (an id match wins), `--project` picks
a project, `--` ends the options, and the other words are a new name. The prompt
and the CLI share `split_argv`; they differ in how a line becomes an argv
(`split_line`), in the output modes, and in the default target: the prompt has a
highlighted row, the CLI has none.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

from panel import goals as _goals, parsers as _parsers, state as _state
from panel.core import Goal, Group, Session

# Option name -> whether it takes a value.
OPTIONS = {
    "--goal": True,
    "--slice": True,
    "--project": True,
    "--json": False,
    "--all": False,
}


class CommandError(Exception):
    """A command refused before anything changed; the message is one line."""


@dataclass(frozen=True)
class Command:
    """A parsed command line: noun, verb, then the remaining words as typed."""
    noun: str
    verb: str = ""
    rest: str = ""


@dataclass(frozen=True)
class Context:
    """Where a command runs: its default project and, in the prompt, the row.

    *prompt* only picks the wording of a missing-target refusal. A relative
    `--project` resolves against *base*, else against *project*.
    """

    project: str | None = None
    prompt: bool = True
    current: Goal | None = None
    current_kind: str = "goal"
    slice_parent: str = ""
    session: Session | None = None
    base: str | None = None


@dataclass(frozen=True)
class Result:
    """What one command did. *message* is the footer text."""

    message: str
    ok: bool = True
    action: str = ""
    changed: bool = False
    project: str | None = None
    goal: Goal | None = None
    slice: Goal | None = None
    session: Session | None = None

    @property
    def node(self) -> Goal | Session | None:
        """The goal, slice or session the command acted on."""
        return self.session or self.slice or self.goal


def parse_command(text: str) -> Command | None:
    """Split a `:` line into a `Command`; None for an empty line."""
    parts = text.strip().lstrip(":").split(None, 2)
    return Command(*parts) if parts else None


def _add_option(options: dict, name: str, value) -> None:
    if name.lstrip("-") in options:
        raise CommandError(f"{name} given twice")
    if OPTIONS[name] and not value:
        raise CommandError(f"{name} needs a value")
    if not OPTIONS[name]:
        if value is not None:
            raise CommandError(f"{name} takes no value")
        value = True
    options[name.lstrip("-")] = value


_WORD_RE = re.compile(r"\S+")
_QUOTED_RE = re.compile(r"""(?:"([^"]*)"|'([^']*)')(?=\s|$)""")


def split_line(text: str) -> list[str]:
    """A `:` line as an argv for `split_argv`.

    Words split on whitespace and stay as typed, quotes included; only an
    option value may be quoted.
    """
    argv: list[str] = []
    option = ""  # the value option still waiting for its value
    at = 0
    while found := _WORD_RE.search(text, at):
        word, at = found[0], found.end()
        if word == "--":
            return argv + [word] + text[at:].split()
        name, equals, value = word.partition("=")
        start, prefix = found.start(), ""
        if equals and OPTIONS.get(name):
            start, prefix = start + len(name) + 1, f"{name}="
        elif not option:
            value = ""
        else:
            name, value = option, word
        if value[:1] in ("'", '"'):
            quoted = _QUOTED_RE.match(text, start)
            if not quoted:
                raise CommandError(f"{name} has an unmatched quote")
            word = prefix + (quoted[1] if quoted[1] is not None else quoted[2])
            at = quoted.end()
        argv.append(word)
        option = word if OPTIONS.get(word) else ""
    return argv


def split_argv(argv: list[str]) -> tuple[dict, list[str]]:
    """Options from anywhere in *argv*, then the bare words; `--` ends options."""
    options: dict = {}
    words: list[str] = []
    args = iter(argv)
    for arg in args:
        if arg == "--":
            words.extend(args)
            break
        if not arg.startswith("--"):
            words.append(arg)
            continue
        name, equals, value = arg.partition("=")
        if name not in OPTIONS:
            raise CommandError(f"unknown option: {name}")
        if not equals:
            value = None
            if OPTIONS[name]:
                value = next(args, None)
                if value is not None and value.startswith("--"):
                    value = None
        _add_option(options, name, value)
    return options, words


def _known_project(index, project: str) -> bool:
    return project in index or project in index.loose


def resolve_project(path: str, base: str | None) -> str:
    """A `--project` value as a project key: absolute, relative to *base*.

    A path the store already knows is kept; any other has its symlinks
    resolved, as the caller's own `pwd -P` does.
    """
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        if not base:
            raise CommandError("--project needs an absolute path here")
        path = os.path.join(base, path)
    literal = os.path.normpath(path)
    if _known_project(load_index(), literal):
        return literal
    return os.path.realpath(path)


def load_index():
    """Goals by project; refused while goals.json is unreadable."""
    index, unreadable = _goals.load_goals()
    if unreadable:
        raise _state.GoalStoreError(_state.GOALS_UNREADABLE)
    return index


def _tree(index, project: str) -> dict[str, list[Goal]]:
    """Goals by parent id (`""` for top-level) in one project."""
    return _goals.goal_tree(Group(project, goals=index.get(project, [])))[0]


def _search_order(index, project: str | None, explicit: bool) -> list[str]:
    """Where an id is looked up: the project first, then any other one."""
    first = [project] if project else []
    if explicit:
        return first
    return first + [p for p in index if p != project]


def _available(nodes: list[Goal]) -> str:
    return ", ".join(f'"{n.name}"' for n in nodes) or "(none)"


def _match(nodes: list[Goal], value: str, noun: str, where: str) -> Goal:
    """The node in *nodes* with id *value*, else the one of that name."""
    for node in nodes:
        if node.id == value:
            return node
    name = " ".join(value.split()).lower()
    found = [n for n in nodes if n.name.lower() == name]
    if len(found) == 1:
        return found[0]
    if found:
        ids = ", ".join(n.id for n in found)
        raise CommandError(f"several {noun}s are named '{value}': {ids}")
    raise CommandError(
        f"no {noun} '{value}' in {where}; available: {_available(nodes)}"
    )


def find_goal(
    index, project: str | None, value: str, explicit: bool
) -> tuple[str, Goal]:
    """(project, top-level goal) for `--goal` *value*."""
    for cwd in _search_order(index, project, explicit):
        for parent, nodes in _tree(index, cwd).items():
            for node in nodes:
                if node.id != value:
                    continue
                if parent:
                    raise CommandError(f"'{value}' is a slice, not a goal")
                return cwd, node
    if not project:
        raise CommandError(f"no goal with id '{value}'; no project to search")
    return project, _match(
        _tree(index, project).get("", []), value, "goal", project
    )


def find_slice(
    index, project: str | None, value: str, explicit: bool, goal: str | None
) -> tuple[str, Goal]:
    """(project, slice) for `--slice` *value*, inside `--goal` when given.

    Without a goal only an id works: a slice name is unique in its goal alone.
    """
    if goal is not None:
        project, parent = find_goal(index, project, goal, explicit)
        slices = _tree(index, project).get(parent.id, [])
        return project, _match(slices, value, "slice", f"goal '{parent.name}'")
    for cwd in _search_order(index, project, explicit):
        for parent, nodes in _tree(index, cwd).items():
            for node in nodes:
                if parent and node.id == value:
                    return cwd, node
    raise CommandError(
        f"no slice with id '{value}'; name a slice with --goal G --slice S"
    )


# Options each action takes besides `--json`.
_ACTIONS = {
    ("goal", "create"): {"project"},
    ("goal", "rename"): {"project", "goal"},
    ("goal", "done"): {"project", "goal"},
    ("goal", "reopen"): {"project", "goal"},
    ("slice", "create"): {"project", "goal"},
    ("slice", "rename"): {"project", "goal", "slice"},
    ("slice", "done"): {"project", "goal", "slice"},
    ("slice", "reopen"): {"project", "goal", "slice"},
    ("session", "rename"): set(),
}

_PURPOSE = {
    "rename": "to rename it",
    "done": "to mark it done",
    "reopen": "to reopen it",
}


def unknown(command: Command) -> str:
    known = command.noun in ("goal", "slice", "session")
    typed = f"{command.noun} {command.verb}".rstrip() if known else command.noun
    return f"unknown command: {typed}"


def _target(
    noun: str, verb: str, options: dict, context: Context, project: str | None
) -> tuple[str, str]:
    """(project, id) of the goal or slice to change: named, else highlighted."""
    explicit = "project" in options
    if noun in options:
        index = load_index()
        if noun == "goal":
            cwd, node = find_goal(index, project, options["goal"], explicit)
        else:
            cwd, node = find_slice(
                index, project, options["slice"], explicit, options.get("goal")
            )
        return cwd, node.id
    if not context.prompt or "goal" in options:
        raise CommandError(f"{noun} {verb} needs --{noun}")
    if (
        context.current is None
        or context.current_kind != noun
        or context.project is None
        or project != context.project
    ):
        raise CommandError(f"highlight a {noun} {_PURPOSE[verb]}")
    return context.project, context.current.id


def _create(
    noun: str, name: str, options: dict, context: Context, project: str | None
) -> Result:
    action = f"{noun} create"
    if noun == "goal":
        if project is None:
            raise CommandError("no project to put a goal in")
        if (
            "project" in options
            and not os.path.isdir(project)
            and not _known_project(load_index(), project)
        ):
            raise CommandError(
                f"no such directory or known project: {project}"
            )
        written = _goals.create_node(project, "", name, noun)
        return _created(action, project, written)
    if "goal" in options:
        cwd, goal = find_goal(
            load_index(), project, options["goal"], "project" in options
        )
        parent = goal.id
    else:
        if not context.prompt:
            raise CommandError("slice create needs --goal")
        cwd = context.project
        parent = context.slice_parent
        if not parent and context.current is not None:
            current = context.current
            parent = (
                current.parent if context.current_kind == "slice"
                else current.id
            )
        if cwd is None or not parent or project != cwd:
            raise CommandError("highlight a goal to create a slice in")
    written = _goals.create_node(cwd, parent, name, noun)
    return _created(action, cwd, written)


def _created(action: str, project: str, written: _goals.Written) -> Result:
    noun = action.split()[0]
    return Result(
        f"created {noun} '{written.node.name}'", True, action, True, project,
        written.goal, written.slice,
    )


def _run(command: Command, options: dict, context: Context) -> Result:
    noun, verb, name = command.noun, command.verb, command.rest
    action = f"{noun} {verb}"
    allowed = _ACTIONS.get((noun, verb))
    if allowed is None:
        raise CommandError(unknown(command))
    extra = sorted(set(options) - allowed - {"json"})
    if extra:
        raise CommandError(f"{action} takes no --{extra[0]}")

    if noun == "session":
        session = context.session
        if session is None:
            raise CommandError("highlight a session to rename it")
        title = _parsers.write_title(session.path, session.harness, name)
        return Result(
            f"renamed session to '{title}'", True, action, True,
            session.cwd, session=session,
        )

    project = context.project
    if "project" in options:
        project = resolve_project(
            options["project"], context.base or context.project
        )
    if verb == "create":
        return _create(noun, name, options, context, project)
    if verb in ("done", "reopen") and name:
        raise CommandError(f"unexpected words: {name}; name it with --{noun}")

    cwd, node_id = _target(noun, verb, options, context, project)
    if verb == "rename":
        written = _goals.rename_goal(cwd, node_id, name, noun)
        stored = written.node.name
        message = (
            f"renamed {noun} to '{stored}'" if written.changed
            else f"no change: {noun} is already named '{stored}'"
        )
    else:
        written = _goals.set_goal_done(cwd, node_id, verb == "done")
        word, state = (
            ("done", "done") if verb == "done" else ("reopened", "open")
        )
        label = written.node.name
        message = (
            f"{word}: '{label}'" if written.changed
            else f"no change: '{label}' is already {state}"
        )
    return Result(
        message, True, action, written.changed, cwd, written.goal,
        written.slice,
    )


def execute(command: Command, options: dict, context: Context) -> Result:
    """Run one command; a refusal comes back as a `Result`, never an exception."""
    try:
        return _run(command, options, context)
    except (CommandError, _parsers.TitleError) as e:
        message = str(e)
    except (_state.GoalError, OSError) as e:
        message = _state._store_error_message(_state.GOALS_STORE, e)
    return Result(message, ok=False, action=f"{command.noun} {command.verb}".rstrip())


def command_from_words(words: list[str]) -> Command:
    """The command in the words left once the options are out."""
    return Command(
        words[0], words[1] if len(words) > 1 else "", " ".join(words[2:])
    )


def execute_line(text: str, context: Context) -> Result:
    """Run one `:` line."""
    command = parse_command(text)
    if command is None:
        return Result("", ok=False)
    # A session title is taken verbatim; every other line has options.
    if command.noun == "session":
        return execute(command, {}, context)
    try:
        options, words = split_argv(split_line(text.strip().lstrip(":")))
        for name in ("json", "all"):
            if name in options:
                raise CommandError(f"--{name} works only from the shell")
        if not words:
            raise CommandError("no command")
    except CommandError as e:
        return Result(str(e), ok=False)
    return execute(command_from_words(words), options, context)
