"""Shared fixtures for the goal tests: one panel module, a session builder and
a base case that points the goal store at a temp dir."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.panel_loader import load_panel

panel = load_panel()


def session(sid: str, cwd: str, ts: float, title: str = "") -> panel.Session:
    return panel.Session(
        path=f"/tmp/{sid}.jsonl", id=sid, cwd=cwd, created=ts, last_ts=ts,
        name=title or sid,
    )


def run_command(
    text, cwd, current=None, current_kind="goal", slice_parent="", session=None
):
    """Run one `:` line as the prompt does; (footer message, node)."""
    result = panel.commands.execute_line(text, panel.commands.Context(
        cwd, True, current, current_kind, slice_parent, session
    ))
    return result.message, result.node


class GoalStoreCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        for name, value in (
            ("STATE_DIR", str(Path(self.tmpdir.name) / "state")),
            ("_goals_cache", None),
        ):
            patcher = mock.patch.object(panel.state, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.file = Path(panel.state.STATE_DIR) / "goals.json"
