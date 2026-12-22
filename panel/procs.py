"""Process-table snapshots and agent command detection."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess

from panel import core
from panel.core import (
    CLAUDE_SESSION_ARG_RE,
    PI_SESSION_ARG_RE,
    SHELL_PROCESS_NAMES,
    Proc,
)


PS_ARGS = ["ps", "-axo", "pid=,ppid=,command="]


def process_table(timeout: float = 5) -> list[Proc]:
    """One bounded process snapshot, reused for status and pane liveness.

    `SASSY_CODE_PROCS_FIXTURE` names a file holding a `ps` snapshot in the same
    format and replaces the live one. Liveness (and with it `in progress` and
    `needs input`) otherwise depends on an agent process existing, so a demo
    store cannot show the working states without it.
    """
    fixture = os.environ.get("SASSY_CODE_PROCS_FIXTURE")
    if fixture:
        try:
            with open(fixture) as f:
                out = f.read()
        except OSError:
            return []
    else:
        try:
            out = subprocess.run(
                PS_ARGS,
                capture_output=True,
                text=True,
                timeout=timeout,
            ).stdout
        except Exception:
            return []
    procs = []
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 2:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        command = parts[2] if len(parts) > 2 else ""
        procs.append(Proc(pid, ppid, command))
    return procs


def descendants(root_pids: set[int], procs: list[Proc]) -> set[int]:
    """Return the roots and every process below them in the process tree."""
    children: dict[int, list[int]] = {}
    for p in procs:
        children.setdefault(p.ppid, []).append(p.pid)
    result = set(root_pids)
    stack = list(root_pids)
    while stack:
        pid = stack.pop()
        for child in children.get(pid, []):
            if child not in result:
                result.add(child)
                stack.append(child)
    return result


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _is_shell_command_text(tokens: list[str], index: int) -> bool:
    """True when tokens[index] is inside a shell's `-c` command string."""
    for shell_index in range(index):
        if os.path.basename(tokens[shell_index]) not in SHELL_PROCESS_NAMES:
            continue
        for option in tokens[shell_index + 1:index]:
            if option.startswith("-") and "c" in option[1:]:
                return True
            if not option.startswith("-"):
                break
    return False


def _runs_program(command: str, names: set[str]) -> bool:
    """True when the command actually executes one of *names*.

    tmux starts a pane command through a shell, so the pane's root process
    command can contain `pi --session ...` or `claude --resume ...` even though
    the live agent is a child. Shell `-c` text is not the executable.
    """
    tokens = _tokens(command)
    for index, token in enumerate(tokens):
        if os.path.basename(token) not in names:
            continue
        if not _is_shell_command_text(tokens, index):
            return True
    return False


def command_is_pi(command: str) -> bool:
    return _runs_program(command, {"pi"})


def command_is_claude(command: str) -> bool:
    # Native installs run `claude`; npm installs run
    # `node .../@anthropic-ai/claude-code/cli.js`. A script or grep that merely
    # mentions that path is not the agent, so the hint only counts when the
    # executable is a JavaScript runtime.
    if _runs_program(command, {"claude"}):
        return True
    tokens = _tokens(command)
    for index, token in enumerate(tokens):
        if os.path.basename(token) not in {"node", "bun", "deno"}:
            continue
        if _is_shell_command_text(tokens, index):
            continue
        if any(
            "claude-code" in arg or "@anthropic-ai/claude" in arg
            for arg in tokens[index + 1:]
        ):
            return True
    return False


def command_harness(command: str) -> str | None:
    """Which supported harness a process command belongs to, if any."""
    if command_is_pi(command):
        return "pi"
    if command_is_claude(command):
        return "claude"
    return None


def session_id_from_command(
    command: str, harness: str | None = None
) -> str | None:
    harness = harness or command_harness(command) or "pi"
    pattern = (
        CLAUDE_SESSION_ARG_RE if harness == "claude" else PI_SESSION_ARG_RE
    )
    match = pattern.search(command)
    if not match:
        return None
    return match.group(1).strip("'\"").rstrip(";")


def running_session_processes(
    procs: list[Proc] | None = None,
) -> dict[str, set[int]]:
    """Map a resumed session argument to the PIDs running it."""
    procs = process_table() if procs is None else procs
    found: dict[str, set[int]] = {}
    for p in procs:
        harness = command_harness(p.command)
        if not harness:
            continue
        sid = session_id_from_command(p.command, harness)
        if sid:
            found.setdefault(sid, set()).add(p.pid)
    return found


# Commands that run until someone stops them. Matched against the start of one
# shell statement; anything unrecognised counts as finite work.
SERVER_COMMAND_RE = re.compile(
    r"""(?:npx\s+|bunx\s+|pnpm\s+exec\s+|yarn\s+exec\s+)?(?:
        (?:npm|pnpm|yarn|bun)(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+(?:run\s+)?
            (?:(?:dev|start|serve|preview|watch|storybook)(?::[\w:-]+)?
               |[\w:-]+:watch)(?!\S)
        |vite(?:\s+(?:dev|serve|preview)(?!\S)|\s+-|\s*$)
        |(?:next|nuxt|astro|remix|wrangler|storybook)\s+(?:dev|start|preview)(?!\S)
        |expo\s+start(?!\S)
        |(?:ng|webpack|mkdocs|jekyll)\s+serve(?!\S)
        |(?:webpack-dev-server|nodemon|http-server|live-server|uvicorn|gunicorn)(?!\S)
        |tsx\s+watch(?!\S)
        |python[\d.]*\s+(?:-m\s+http\.server|\S*manage\.py\s+runserver)(?!\S)
        |flask\s+run(?!\S)
        |(?:bin/)?rails\s+s(?:erver)?(?!\S)
        |php\s+-S(?!\S)
        |hugo\s+server(?!\S)
        |docker(?:-|\s+)compose\s+(?:-\S+\s+\S+\s+)*up(?!\S)
            (?!.*\s(?:-d|--detach|--wait|--exit-code-from|--abort-on-container-exit)(?!\S))
        |(?!gh\s)\S+\s(?:.*\s)?--watch(?:All)?(?!\S)
    )""",
    re.X,
)
# `ps` prints a newline inside an argument as `\\012`. A lone `&` separates
# statements; the one in `2>&1` or `&>` does not.
STATEMENT_RE = re.compile(r"\\012|\n|;|&&|\|\||(?<![>&])&(?![>&])")
STATEMENT_PREFIX_RE = re.compile(r"(?:(?:[A-Za-z_]\w*=\S*|nohup|exec|env)\s+)*")


def is_server_command(command: str) -> bool:
    """True when a shell command ends in a dev server or a watcher.

    The last statement decides: `cd app && npm run dev` serves, while
    `npm run dev & npm test` ends when the tests do.
    """
    statements = [part.strip(" \t(){}") for part in STATEMENT_RE.split(command)]
    statements = [part for part in statements if part and part != "wait"]
    if not statements:
        return False
    last = statements[-1]
    last = last[STATEMENT_PREFIX_RE.match(last).end():]
    return bool(SERVER_COMMAND_RE.match(last.split("|")[0].strip()))


def claude_shell_commands(pid: int, procs: list[Proc]) -> list[str]:
    """What each shell Claude Code started under *pid* was asked to run.

    Claude wraps a Bash call as `<shell> -c source <shell-snapshot> ... && eval
    '<command>' ...`. Other children (MCP servers) carry no snapshot. A wrapper
    that does not parse is returned whole, so it still counts as a shell.
    """
    commands = []
    for p in procs:
        if p.ppid != pid or "/shell-snapshots/" not in p.command:
            continue
        tokens = _tokens(p.command)
        at = tokens.index("eval") + 1 if "eval" in tokens else len(tokens)
        commands.append(tokens[at] if at < len(tokens) else p.command)
    return commands


def _claude_is_working(status, pid: int, procs: list[Proc]) -> bool:
    if status == "busy":
        return True
    if status != "shell":
        return False
    commands = claude_shell_commands(pid, procs)
    return not commands or not all(map(is_server_command, commands))


def working_claude_sessions(procs: list[Proc]) -> set[str]:
    """Session ids whose Claude Code process has work running right now.

    Each running Claude Code process keeps `<config>/sessions/<pid>.json`
    current. `busy` covers the main turn *and* background agents that outlive
    it, which the transcript cannot tell from a finished turn. `shell` means
    only background shells are left: tests or a build are work the agent is
    waiting for, a dev server is not (`is_server_command`). A crash can leave a file behind, so the pid must still be a Claude process;
    an empty snapshot is unknown, not dead, and skips that check. Versions
    that write no status simply never appear here.
    """
    directory = os.path.join(
        os.path.dirname(os.path.normpath(core.CLAUDE_SESSIONS_DIR)), "sessions"
    )
    try:
        names = os.listdir(directory)
    except OSError:
        return set()
    commands = {str(p.pid): p.command for p in procs}
    busy = set()
    for name in names:
        pid, ext = os.path.splitext(name)
        if ext != ".json" or not pid.isdigit():
            continue
        if procs and not command_is_claude(commands.get(pid, "")):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                record = json.load(f)
        except (OSError, ValueError):
            continue  # exited, or caught mid-write: the next refresh reads it
        if isinstance(record, dict) and _claude_is_working(
            record.get("status"), int(pid), procs
        ):
            busy.add(str(record.get("sessionId") or ""))
    busy.discard("")
    return busy
