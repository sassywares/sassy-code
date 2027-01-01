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


_JS_RUNTIMES = {"node", "bun", "deno"}
_INTERPRETERS = SHELL_PROCESS_NAMES | _JS_RUNTIMES


def _program_path(
    tokens: list[str], start: int, *, script: bool = False,
) -> tuple[str, int]:
    """Read one executable or script path and return the next argument index."""
    if start >= len(tokens):
        return "", start
    path = tokens[start]
    at = start + 1
    if not path.startswith(("/", "./", "../")):
        return path, at
    name = os.path.basename(path)
    if not script and (name in _INTERPRETERS or name in core.HARNESS):
        return path, at

    # ps can flatten a directory like "/opt/node tools/bin". In script
    # position even "node" can be a directory fragment, not the executable.
    # Treat a bin directory's child as complete and bin/foo as a separate path.
    for i in range(at, len(tokens)):
        if tokens[i].startswith(("-", "/", "./", "../", "bin/", "sbin/")):
            break
        if os.path.basename(os.path.dirname(path)) in ("bin", "sbin"):
            break
        if path.endswith((".js", ".mjs", ".cjs", ".sh", ".py")):
            break
        if "/" in tokens[i]:
            path = tokens[i]
            at = i + 1
    return " ".join(tokens[start:at]), at


# Only skip options whose arity we know. In particular, shell -c, JS eval
# and print modes do not put a script in the next argument.
_JS_FLAGS = {"--no-warnings", "--trace-warnings", "--enable-source-maps"}
_OPERANDS = {
    "node": {
        "-r", "--require", "--import", "--loader", "--experimental-loader",
        "--max-old-space-size", "--conditions", "--env-file", "--title",
    },
    "bun": {"-r", "--require", "--preload", "--env-file", "--config"},
    "deno": {"-c", "--config", "--import-map"},
}
_SHELL_OPERANDS = {"-o", "-O", "--rcfile", "--init-file"}


def _script_index(program: str, tokens: list[str], at: int) -> int:
    if program in ("bun", "deno") and at < len(tokens) and tokens[at] == "run":
        at += 1
    shell = program in SHELL_PROCESS_NAMES
    operands = _OPERANDS.get(program, _SHELL_OPERANDS)
    while at < len(tokens) and tokens[at].startswith("-"):
        arg = tokens[at]
        option, equals, _ = arg.partition("=")
        if arg == "--":
            return at + 1
        if option in operands:
            at += 1 if equals else 2
        elif shell and re.fullmatch(r"-[euxlfp]+", arg):
            at += 1
        elif not shell and arg in _JS_FLAGS:
            at += 1
        elif program == "deno" and arg in ("-A", "--allow-all", "-r", "--reload"):
            at += 1
        else:
            return len(tokens)
    return at


def _agent_program(tokens: list[str]) -> tuple[str | None, int]:
    """Identify the harness and the start of its arguments, past any wrapper."""
    at = 0
    if tokens and os.path.basename(tokens[0]) == "env":
        at = 1
        while at < len(tokens):
            arg = tokens[at]
            if arg in ("-u", "--unset"):
                at += 2
            elif arg.startswith("PI_PROFILES_STATE_DIR=/") and re.match(
                r"PI_PROFILES_STATE_DIR=(/.+?) \1/bin/pi(?: |$)", " ".join(tokens[at:])
            ):
                # The launcher's shim repeats the exact state directory, even
                # when ps has dropped the quotes around both paths.
                return "pi", next(
                    (i + 1 for i in range(at + 1, len(tokens))
                     if tokens[i].endswith("/bin/pi")), at + 1,
                )
            elif arg in ("-i", "--ignore-environment", "--") or re.match(r"\w+=", arg):
                at += 1
            else:
                break

    path, at = _program_path(tokens, at)
    program = os.path.basename(path)
    if program not in _INTERPRETERS:
        return (program if program in core.HARNESS else None), at

    at = _script_index(program, tokens, at)
    script, at = _program_path(tokens, at, script=True)
    name = os.path.basename(script)
    if name in core.HARNESS:
        return name, at
    if program in _JS_RUNTIMES and re.search(
        r"(?:^|/)(?:claude-code|@anthropic-ai/claude)(?:/|$)", script
    ):
        return "claude", at
    return None, at


def command_harness(command: str) -> str | None:
    """Recognise the executable or an interpreter's script, not its arguments."""
    return _agent_program(_tokens(command))[0]


def command_is_pi(command: str) -> bool:
    return command_harness(command) == "pi"


def command_is_claude(command: str) -> bool:
    return command_harness(command) == "claude"


def _session_pattern(harness: str) -> re.Pattern:
    return CLAUDE_SESSION_ARG_RE if harness == "claude" else PI_SESSION_ARG_RE


def presentation_session_id(command: str, harness: str) -> str | None:
    """Require a persistent agent's own selector before refusing an open."""
    tokens = _tokens(command)
    program, at = _agent_program(tokens)
    if program != harness:
        return None
    disposable = "--no-session-persistence" if harness == "claude" else "--no-session"
    pattern = _session_pattern(harness)
    sid = None
    options = True
    while at < len(tokens):
        arg = tokens[at]
        at += 1
        if arg == "--":
            break
        if options and arg == disposable:
            return None
        if not arg.startswith("-") or re.search(r"\s", arg):
            # ps flattens prompt text. A possible prompt can still contain a
            # real selector, but cannot safely cancel one with --no-session.
            options = False
            continue
        if harness == "pi" and arg == "--mode":
            at += 1
            continue
        match = pattern.fullmatch(arg if "=" in arg else " ".join(tokens[at - 1:at + 1]))
        if match:
            sid = sid or match.group(1).rstrip(";")
            if "=" not in arg:
                at += 1
    return sid


def session_id_from_command(
    command: str, harness: str | None = None
) -> str | None:
    harness = harness or command_harness(command) or "pi"
    match = _session_pattern(harness).search(command)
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


def registry_dir(harness: str) -> str:
    """Where *harness* records its running processes, or "" if it does not."""
    spec = core.HARNESS[harness].get("registry")
    if not spec:
        return ""
    store, name = spec
    return os.path.join(
        os.path.dirname(os.path.normpath(getattr(core, store))), name
    )


def registry_record(harness: str, pid: int) -> dict:
    """The live record of one process; {} when missing or unreadable."""
    directory = registry_dir(harness)
    if not directory:
        return {}
    try:
        with open(os.path.join(directory, f"{pid}.json"), encoding="utf-8") as f:
            record = json.load(f)
    except (OSError, ValueError):
        return {}  # exited, or caught mid-write
    return record if isinstance(record, dict) else {}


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
    directory = registry_dir("claude")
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
        # An unreadable record is read again at the next refresh.
        record = registry_record("claude", int(pid))
        if record and _claude_is_working(
            record.get("status"), int(pid), procs
        ):
            busy.add(str(record.get("sessionId") or ""))
    busy.discard("")
    return busy
