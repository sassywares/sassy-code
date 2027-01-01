"""State directory and JSON stores: `goals.json`, `sessions.json`, `current`.

Every panel state file goes through this module: the state directory, the
one-time migration of the old `~/.sassy-code-current`, both JSON stores with
their validation, mtime/size caches and corrupt-file guards, and the session
done marks. A corrupt store hides its data, refuses edits and is never
overwritten.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable

from panel import core
from panel.core import (
    CURRENT_STATE,
    GOALS_STATE,
    SESSIONS_STATE,
    Goal,
    Session,
)


# `SASSY_CODE_STATE_DIR` points the whole state dir elsewhere: the screenshot
# capture (`.agents/skills/sassy-code-shot/`) mounts a demo store here so a
# fixture run never reads or writes the real one.
STATE_DIR = os.path.expanduser(
    os.environ.get("SASSY_CODE_STATE_DIR") or "~/.sassywares/sassy-code"
)


def state_path(name: str) -> str:
    return os.path.join(STATE_DIR, name)


def ensure_state_dir() -> None:
    os.makedirs(STATE_DIR, exist_ok=True)


def migrate_state() -> None:
    """Move the old current-session file into the state dir, once. New wins."""
    new = state_path(CURRENT_STATE)
    if os.path.exists(new) or not os.path.exists(core.LEGACY_STATE_FILE):
        return
    try:
        ensure_state_dir()
        shutil.move(core.LEGACY_STATE_FILE, new)
    except OSError:
        pass


def _read_state() -> str:
    try:
        with open(state_path(CURRENT_STATE)) as f:
            return f.read().strip()
    except OSError:
        return ""


def _write_state(session_id: str) -> None:
    try:
        write_current(session_id)
    except OSError:
        pass


class GoalError(Exception):
    """A goal action refused; the message is shown in the footer."""


class GoalStoreError(GoalError):
    """goals.json is corrupt or unreadable; the action was refused."""


class SessionError(Exception):
    """A session-state action refused; the message is shown in the footer."""


class TrashError(Exception):
    """The trash index refused a read or edit; the message goes in the footer."""


GOALS_UNREADABLE = "goals.json is unreadable: goals hidden, edits refused"
SESSIONS_UNREADABLE = (
    "sessions.json is unreadable: done marks hidden, edits refused"
)
TRASH_UNREADABLE = "trash is unreadable: entries hidden, edits refused"


def goal_from_record(r: dict) -> Goal:
    created = r.get("created")
    return Goal(
        id=r["id"],
        name=r["name"],
        created=float(created) if isinstance(created, (int, float)) else 0.0,
        done=bool(r.get("done")),
        collapsed=bool(r.get("collapsed")),
        sessions=[i for i in r.get("sessions", []) if isinstance(i, str)],
        parent=r.get("parent") if isinstance(r.get("parent"), str) else "",
    )


@dataclass(frozen=True)
class Store:
    """One JSON state file: its shape, its error class and its cache slot.

    Every store reads, caches, guards and writes through the same helpers; only
    the file name, validator, error message and payload shape differ.
    """

    name: str
    filename: str
    root: str
    cache_var: str
    error: type[Exception]
    unreadable: str
    save_error: str
    valid: Callable[[Any], bool]
    convert: Callable[[dict], Any]
    empty: Callable[[], Any]


# (stamp, converted payload, unreadable) of the last file read, per store.
_sessions_cache: tuple | None = None
_goals_cache: tuple | None = None
_trash_cache: tuple | None = None


def _valid_done_record(record) -> bool:
    """A done mark's shape: a bool flag and an optional epoch timestamp."""
    if not isinstance(record, dict):
        return False
    if not isinstance(record.get("done", False), bool):
        return False
    done_at = record.get("done_at")
    return done_at is None or isinstance(done_at, (int, float))


def _valid_sessions(data) -> bool:
    if not isinstance(data, dict) or data.get("version") != 1:
        return False
    records = data.get("sessions")
    if not isinstance(records, dict):
        return False
    for sid, record in records.items():
        if not isinstance(sid, str) or not _valid_done_record(record):
            return False
    return True


def _valid_trash(data) -> bool:
    if not isinstance(data, dict) or data.get("version") != 1:
        return False
    entries = data.get("entries")
    if not isinstance(entries, list):
        return False
    for entry in entries:
        if not isinstance(entry, dict):
            return False
        if not isinstance(entry.get("session_id"), str):
            return False
        if not isinstance(entry.get("harness"), str):
            return False
        if not isinstance(entry.get("title"), str):
            return False
        for field in ("original_path", "trashed_path", "cwd"):
            if not isinstance(entry.get(field), str):
                return False
        goal_id = entry.get("goal_id", "")
        if not isinstance(goal_id, str):
            return False
        if not isinstance(entry.get("deleted_at"), (int, float)):
            return False
        done = entry.get("done")
        if done is not None and not _valid_done_record(done):
            return False
        loose = entry.get("loose", False)
        if not isinstance(loose, bool):
            return False
    return True


def _valid_goals(data) -> bool:
    if not isinstance(data, dict) or data.get("version") != 1:
        return False
    projects = data.get("projects")
    if not isinstance(projects, dict):
        return False
    for goals in projects.values():
        if not isinstance(goals, list):
            return False
        for g in goals:
            if not (
                isinstance(g, dict)
                and isinstance(g.get("id"), str)
                and isinstance(g.get("name"), str)
                and isinstance(g.get("sessions", []), list)
            ):
                return False
    loose = data.get("loose", {})
    if not isinstance(loose, dict):
        return False
    for ids in loose.values():
        if not isinstance(ids, list) or not all(
            isinstance(i, str) for i in ids
        ):
            return False
    return True


class GoalIndex(dict):
    """Goals by project cwd, plus explicit-loose ids by cwd (A3).

    The mapping keeps `load_goals()`'s historical shape; the loose marks ride
    along on the same cached read so `attach_goals()` needs no second file
    access. Explicit loose membership wins over inherited membership.
    """

    loose: dict[str, set[str]]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.loose = {}


def _goal_records(data: dict) -> GoalIndex:
    index = GoalIndex({
        cwd: [goal_from_record(r) for r in records]
        for cwd, records in data["projects"].items()
    })
    index.loose = {
        cwd: set(ids) for cwd, ids in data.get("loose", {}).items()
    }
    return index


_SESSIONS_STORE = Store(
    name="sessions",
    filename=SESSIONS_STATE,
    root="sessions",
    cache_var="_sessions_cache",
    error=SessionError,
    unreadable=SESSIONS_UNREADABLE,
    save_error="could not save done marks",
    valid=_valid_sessions,
    convert=lambda data: data["sessions"],
    empty=dict,
)

GOALS_STORE = Store(
    name="goals",
    filename=GOALS_STATE,
    root="projects",
    cache_var="_goals_cache",
    error=GoalStoreError,
    unreadable=GOALS_UNREADABLE,
    save_error="could not save goal",
    valid=_valid_goals,
    convert=_goal_records,
    empty=dict,
)

TRASH_STORE = Store(
    name="trash",
    filename=os.path.join("trash", "index.json"),
    root="entries",
    cache_var="_trash_cache",
    error=TrashError,
    unreadable=TRASH_UNREADABLE,
    save_error="could not save trash",
    valid=_valid_trash,
    convert=lambda data: data["entries"],
    empty=list,
)


def _empty_store(store: Store) -> dict:
    return {"version": 1, store.root: store.empty()}


def read_store(store: Store) -> dict:
    """Parse a store file. Missing means empty; unreadable raises."""
    try:
        with open(state_path(store.filename)) as f:
            data = json.load(f)
    except FileNotFoundError:
        return _empty_store(store)
    except (OSError, ValueError):
        raise store.error(store.unreadable)
    if not store.valid(data):
        raise store.error(store.unreadable)
    return data


def load_store(store: Store) -> tuple[Any, bool]:
    """Converted payload plus an unreadable flag, cached by file stamp."""
    cache = globals()[store.cache_var]
    try:
        st = os.stat(state_path(store.filename))
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    if cache is not None and cache[0] == stamp:
        return cache[1], cache[2]
    try:
        value, unreadable = store.convert(read_store(store)), False
    except store.error:
        value, unreadable = store.convert(_empty_store(store)), True
    globals()[store.cache_var] = (stamp, value, unreadable)
    return value, unreadable


def write_store_atomic(store: Store, data: dict) -> None:
    """Write a store file through a temp file in the state dir, then rename."""
    ensure_state_dir()
    target = state_path(store.filename)
    os.makedirs(os.path.dirname(target) or STATE_DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=STATE_DIR, prefix=f".{store.name}-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# Returned by a `mutate_store` apply callback that changed nothing, so the
# store is neither written nor invalidated. Unique, not falsy: some callers
# legitimately return False.
NO_WRITE = object()


@contextlib.contextmanager
def _store_lock():
    """Hold the cross-process write lock for the state stores.

    The lock is on its own file: `os.replace` swaps a store's inode.
    """
    ensure_state_dir()
    with open(state_path(".lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield  # closing the file releases the lock


def mutate_store(store: Store, apply):
    """Re-read a store, let *apply* edit it, write atomically.

    One lock spans read, *apply* and write, so concurrent processes never lose
    an update. It is not re-entrant: *apply* must not call `mutate_store`.

    A corrupt file is never overwritten. *apply* may raise the store's error
    to abort before anything is written, or return `NO_WRITE` to skip the
    write entirely. Returns whatever *apply* returns.
    """
    with _store_lock():
        data = read_store(store)
        result = apply(data)
        if result is not NO_WRITE:
            write_store_atomic(store, data)
            globals()[store.cache_var] = None
    return result


def store_guard(store: Store) -> str:
    """A footer warning when a store is unreadable, else ""."""
    _, unreadable = load_store(store)
    return f" {store.unreadable} " if unreadable else ""


def _store_error_message(store: Store, e: Exception) -> str:
    if isinstance(e, OSError):
        return f"{store.save_error}: {e.strerror or e}"
    return str(e)


def read_sessions_file() -> dict:
    """Parse sessions.json. Missing means no marks; unreadable raises."""
    return read_store(_SESSIONS_STORE)


def load_sessions() -> tuple[dict[str, dict], bool]:
    """Done records by session id plus an unreadable flag, cached by file."""
    return load_store(_SESSIONS_STORE)


def mutate_sessions(apply):
    """Re-read sessions.json, let *apply* edit it, write atomically."""
    return mutate_store(_SESSIONS_STORE, apply)


def sessions_guard() -> str:
    """A footer warning when sessions.json is unreadable, else ""."""
    return store_guard(_SESSIONS_STORE)


def _session_revived(s: Session, record: dict | None) -> bool:
    """Whether *s*'s stored done mark is stale because of newer activity."""
    if not record or not record.get("done"):
        return False
    done_at = record.get("done_at")
    return isinstance(done_at, (int, float)) and s.last_ts > done_at


def session_done(s: Session, records: dict[str, dict]) -> bool:
    """Whether the stored done mark still applies to *s* (D8).

    Activity newer than the mark revives the session without writing to the
    store; `x` again marks it done anew.
    """
    record = records.get(s.id)
    return bool(record and record.get("done")) and not _session_revived(
        s, record
    )


def _write_done(records: dict, session_id: str, done: bool) -> None:
    """Write or clear one session's done record."""
    if done:
        records[session_id] = {"done": True, "done_at": time.time()}
    else:
        records.pop(session_id, None)


def toggle_session_done(s: Session) -> bool:
    """Flip a session's done mark; returns the new effective value (D8)."""
    def apply(data: dict) -> bool:
        records = data["sessions"]
        done = not session_done(s, records)  # a revived mark counts as open
        _write_done(records, s.id, done)
        return done

    return mutate_sessions(apply)


def set_session_done(s: Session, done: bool) -> bool:
    """Set a session's done mark; returns whether anything was written.

    The check and the write share one store lock. A mark older than the
    session's last activity already counts as not done (`session_done`).
    """
    def apply(data: dict):
        records = data["sessions"]
        if session_done(s, records) == done:
            return NO_WRITE
        _write_done(records, s.id, done)
        return True

    return mutate_sessions(apply) is not NO_WRITE


def read_trash_file() -> dict:
    """Parse the trash index. Missing means empty; unreadable raises."""
    return read_store(TRASH_STORE)


def load_trash() -> tuple[list[dict], bool]:
    """Trash entries plus an unreadable flag, cached by file stamp."""
    return load_store(TRASH_STORE)


def mutate_trash(apply):
    """Re-read the trash index, let *apply* edit it, write atomically."""
    return mutate_store(TRASH_STORE, apply)


def trash_guard() -> str:
    """A footer warning when the trash index is unreadable, else ""."""
    return store_guard(TRASH_STORE)


def write_current(session_id: str) -> None:
    """Write `current` strictly: an OSError reaches the caller for rollback."""
    ensure_state_dir()
    with open(state_path(CURRENT_STATE), "w") as f:
        f.write(session_id)


def restore_session_done(session_id: str, record: dict | None):
    """Replace a session's done record with *record*; None removes it."""
    def apply(data: dict) -> object:
        records = data["sessions"]
        if record is None:
            if session_id not in records:
                return NO_WRITE
            records.pop(session_id)
            return True
        if records.get(session_id) == record:
            return NO_WRITE
        records[session_id] = record
        return True

    return mutate_sessions(apply)


def clear_session_dones(session_ids) -> dict:
    """Remove several done records in one write; returns what was removed.

    The returned snapshot is what `restore_session_dones` puts back when a
    multi-session delete has to roll back.
    """
    ids = list(dict.fromkeys(session_ids))

    def apply(data: dict) -> object:
        records = data["sessions"]
        removed = {
            sid: records.pop(sid) for sid in ids if sid in records
        }
        return removed if removed else NO_WRITE

    result = mutate_sessions(apply)
    return {} if result is NO_WRITE else result


def restore_session_dones(records: dict) -> None:
    """Put a `clear_session_dones` snapshot back in one write."""
    if not records:
        return

    def apply(data: dict) -> object:
        current = data["sessions"]
        changed = False
        for session_id, record in records.items():
            if current.get(session_id) != record:
                current[session_id] = record
                changed = True
        return True if changed else NO_WRITE

    mutate_sessions(apply)
