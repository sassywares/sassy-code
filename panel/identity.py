"""Which session a command means: one transcript by id, and the calling one.

A transcript's file name carries its session id (`core.HARNESS[h]["file_id"]`),
so a full id or a prefix is found by listing the stores, and only the match is
parsed. The caller is the session its tmux pane holds, else the id in
`SASSY_CODE_SESSION`, and only when that session is mid-turn: an agent running
a command is. Anything else is no answer or a refusal, never a guess.
"""
from __future__ import annotations

import json
import os
import re

from panel import core, panes as _panes, procs as _procs
from panel import status as _status, tmuxctl as _tmux
from panel.core import PaneInfo, Proc, Session

SESSION_ENV = "SASSY_CODE_SESSION"


class UnconfirmedCaller(Exception):
    """A session was found for the caller, but it cannot be confirmed."""


def _unconfirmed(found: str) -> UnconfirmedCaller:
    return UnconfirmedCaller(
        f"session {found} could not be confirmed as the caller; "
        "pass --session ID"
    )


def session_matches(ref: str) -> dict[str, list[tuple[str, str]]]:
    """(path, harness) files by session id, for ids that start with *ref*.

    An exact id is returned alone, even when it also prefixes a longer one.
    """
    found: dict[str, list[tuple[str, str]]] = {}
    for path, harness in _status.session_files():
        named = re.match(core.HARNESS[harness]["file_id"], os.path.basename(path))
        if named and named[1].startswith(ref):
            found.setdefault(named[1], []).append((path, harness))
    return {ref: found[ref]} if ref in found else found


def read_match(files: list[tuple[str, str]]) -> Session | None:
    """The first of one id's files that parses, as `load_groups()` picks it."""
    for path, harness in files:
        session = _status.read_session(path, harness)
        if session:
            return session
    return None


def _header_field(path: str, field: str) -> str:
    try:
        with open(path, errors="replace") as f:
            header = json.loads(f.readline())
    except (OSError, ValueError):
        return ""
    value = header.get(field) if isinstance(header, dict) else ""
    return value if isinstance(value, str) else ""


def _successors(root: Session) -> list[Session]:
    """Sessions switched to from *root*, directly or through each other.

    A switch keeps the process's directory, so only the headers beside *root*
    are read, and only a descendant is parsed. A harness with no parent field
    has none.
    """
    field = core.HARNESS[root.harness].get("parent")
    if not field:
        return []
    directory = os.path.dirname(root.path)
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    links: dict[str, list[str]] = {}
    for name in names:
        if name.endswith(".jsonl"):
            path = os.path.join(directory, name)
            links.setdefault(_header_field(path, field), []).append(path)
    found, seen, queue = [], {root.path}, [root.path]
    while queue:
        for path in links.get(queue.pop(), ()):
            if path in seen:
                continue
            seen.add(path)
            queue.append(path)
            child = _status.read_session(path, root.harness)
            if child:
                found.append(child)
    return found


def _session_with_id(sid: str) -> Session | None:
    """The session with exactly this id; a file that says otherwise refuses."""
    session = read_match(session_matches(sid).get(sid, []))
    if session and session.id != sid:
        raise _unconfirmed(sid)
    return session


def _registered_id(pane: PaneInfo, procs: list[Proc]) -> str:
    """The id a live registry records for the pane's agent, else "".

    The agent is the one nearest the pane process, so a nested agent of
    another harness never answers for it.
    """
    parents = {p.pid: p.ppid for p in procs}

    def depth(pid: int) -> int:
        steps = 0
        while pid != pane.pid and pid in parents and steps < len(parents):
            pid, steps = parents[pid], steps + 1
        return steps

    agents = sorted(
        (depth(p.pid), p.pid, harness)
        for p in _panes.pane_processes(pane, procs)
        if (harness := _procs.command_harness(p.command))
    )
    for _, pid, harness in agents:
        if harness != agents[0][2]:
            continue
        sid = _procs.registry_record(harness, pid).get("sessionId")
        if isinstance(sid, str) and sid:
            return sid
    return ""


def _pane_session(pane_id: str) -> Session | None:
    """The session the pane runs now, as the panel itself would resolve it."""
    panes = _tmux.layout_panes()
    pane = next((p for p in panes if p.id == pane_id), None)
    if pane is None:
        return None
    procs = _procs.process_table()
    # The registry follows `/clear` and `/resume`; the tag and argv do not.
    registered = _registered_id(pane, procs)
    if registered:
        session = _session_with_id(registered)
        if session is None:
            raise _unconfirmed(registered)
        return session
    sessions: dict[str, Session] = {}
    named: list[Session] = []
    for ref in {pane.tag, _panes.pane_running_session(pane, procs)}:
        if not ref:
            continue
        matches = session_matches(ref)
        if len(matches) > 1:
            return None  # an ambiguous command-line prefix would be a guess
        for files in matches.values():
            session = read_match(files)
            if session:
                named.append(session)
                for s in (session, *_successors(session)):
                    sessions[s.id] = s
    claimed = {p.tag for p in panes if p.tag}
    claimed |= set(_procs.running_session_processes(procs))
    target = _panes.pane_live_session(
        pane, sessions, _panes.session_children(sessions), claimed, procs
    )
    for s in named:
        # Still mid-turn yet passed over for another: either could be calling.
        if target and s.id != target.id and _status.pending_turn(s):
            raise _unconfirmed(f"{s.id} or {target.id}")
    return target


def caller_session() -> Session | None:
    """The session this process was started from, or None when unknown.

    Raises `UnconfirmedCaller` for a session found but not visibly mid-turn,
    or when it cannot be told apart from another.
    """
    pane_id = os.environ.get("TMUX_PANE")
    session = _pane_session(pane_id) if pane_id else None
    if session is None:
        ref = os.environ.get(SESSION_ENV)
        session = _session_with_id(ref) if ref else None
    if session and not _status.pending_turn(session):
        raise _unconfirmed(session.id)
    return session
