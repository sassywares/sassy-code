#!/usr/bin/env python3
"""Session parsing tests: UTC timestamps and in-process session switches."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tests.panel_loader import load_panel

panel = load_panel()


def session(
    sid: str,
    ts: float,
    parent: str = "",
    created: float | None = None,
    last_role: str | None = None,
    stop_reason: str | None = None,
) -> panel.Session:
    s = panel.Session(
        path=f"/tmp/{sid}.jsonl",
        id=sid,
        cwd="/proj",
        created=ts if created is None else created,
        last_ts=ts,
        parent_path=parent,
    )
    s.last_role = last_role
    s.last_stop_reason = stop_reason
    return s


class TimestampTests(unittest.TestCase):
    def test_utc_timestamp_keeps_its_instant(self):
        expected = datetime(
            2026, 10, 23, 4, 26, 42, 592000, tzinfo=timezone.utc
        ).timestamp()
        self.assertAlmostEqual(
            panel.iso_to_epoch("2026-10-23T04:26:42.592Z"), expected, places=3
        )

    def test_naive_timestamp_is_read_as_utc(self):
        expected = datetime(
            2026, 10, 23, 4, 26, 42, 592000, tzinfo=timezone.utc
        ).timestamp()
        self.assertAlmostEqual(
            panel.iso_to_epoch("2026-10-23T04:26:42.592"), expected, places=3
        )

    def test_just_created_session_reads_as_now(self):
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.assertEqual(panel.rel_time(panel.iso_to_epoch(stamp)), "now")

    def test_empty_timestamp_is_unknown(self):
        self.assertEqual(panel.iso_to_epoch(""), 0.0)
        self.assertEqual(panel.rel_time(0.0), "?")


class ParseTests(unittest.TestCase):
    def test_parent_session_and_utc_activity_are_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "child.jsonl"
            child_ts = "2026-10-23T04:26:42.592Z"
            path.write_text(
                json.dumps({
                    "type": "session",
                    "id": "child",
                    "cwd": "/proj",
                    "timestamp": child_ts,
                    "parentSession": "/tmp/parent.jsonl",
                }) + "\n"
                + json.dumps({
                    "type": "message",
                    "timestamp": child_ts,
                    "message": {
                        "role": "user",
                        "content": [{"type": "text", "text": "continue"}],
                    },
                }) + "\n"
            )
            s = panel.parse_session(str(path))
            self.assertIsNotNone(s)
            self.assertEqual(s.parent_path, "/tmp/parent.jsonl")
            self.assertEqual(
                s.last_ts,
                datetime(
                    2026, 10, 23, 4, 26, 42, 592000, tzinfo=timezone.utc
                ).timestamp(),
            )


class ClaudeParseTests(unittest.TestCase):
    SID = "11111111-2222-3333-4444-555555555555"

    def write(self, tmp: str, lines: list[dict]) -> str:
        path = Path(tmp) / f"{self.SID}.jsonl"
        path.write_text("".join(json.dumps(o) + "\n" for o in lines))
        return str(path)

    def entry(self, kind: str, ts: str, **extra) -> dict:
        base = {
            "type": kind,
            "sessionId": self.SID,
            "cwd": "/proj",
            "timestamp": ts,
        }
        base.update(extra)
        return base

    def test_claude_transcript_identity_preview_and_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, [
                self.entry(
                    "user", "2026-10-23T04:26:42.592Z",
                    origin={"kind": "human"},
                    message={"role": "user", "content": "fix the login bug"},
                ),
                self.entry(
                    "assistant", "2026-10-23T04:26:43.592Z",
                    message={
                        "role": "assistant", "stop_reason": "end_turn",
                        "content": [{"type": "text", "text": "done"}],
                    },
                ),
            ])
            s = panel.parse_session(path, "claude")
            self.assertIsNotNone(s)
            self.assertEqual(s.harness, "claude")
            self.assertEqual(s.id, self.SID)
            self.assertEqual(s.cwd, "/proj")
            self.assertEqual(s.preview, "fix the login bug")
            self.assertTrue(s.is_complete())
            self.assertEqual(
                s.created,
                datetime(
                    2026, 10, 23, 4, 26, 42, 592000, tzinfo=timezone.utc
                ).timestamp(),
            )

    def test_tool_use_and_tool_result_keep_the_turn_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, [
                self.entry(
                    "user", "2026-10-23T04:26:42.592Z",
                    origin={"kind": "human"},
                    message={"role": "user", "content": "run tests"},
                ),
                self.entry(
                    "assistant", "2026-10-23T04:26:43.592Z",
                    message={
                        "role": "assistant", "stop_reason": "tool_use",
                        "content": [{"type": "tool_use", "name": "Bash"}],
                    },
                ),
                self.entry(
                    "user", "2026-10-23T04:26:44.592Z",
                    message={
                        "role": "user", "content": [
                            {"type": "tool_result", "content": "ok"}
                        ],
                    },
                ),
            ])
            s = panel.parse_session(path, "claude")
            self.assertIsNotNone(s)
            self.assertEqual(s.last_role, "toolResult")
            self.assertFalse(s.is_complete())

    def test_api_error_is_an_error_and_sidechains_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, [
                self.entry(
                    "user", "2026-10-23T04:26:42.592Z",
                    origin={"kind": "human"},
                    message={"role": "user", "content": "hello"},
                ),
                self.entry(
                    "assistant", "2026-10-23T04:26:43.592Z",
                    isApiErrorMessage=True, error="billing_error",
                    message={
                        "role": "assistant", "stop_reason": "stop_sequence",
                        "content": [{"type": "text", "text": "no access"}],
                    },
                ),
                # A subagent's newest turn must not change the main status.
                self.entry(
                    "assistant", "2026-10-23T04:26:44.592Z",
                    isSidechain=True, sessionId="99999999-8888-7777-6666-555555555555",
                    cwd="/subagent",
                    message={
                        "role": "assistant", "stop_reason": "tool_use",
                        "content": [{"type": "tool_use"}],
                    },
                ),
            ])
            s = panel.parse_session(path, "claude")
            self.assertIsNotNone(s)
            self.assertEqual(s.id, self.SID)
            self.assertEqual(s.cwd, "/proj")
            self.assertEqual(s.status, "error")
            self.assertTrue(s.is_complete())

    def test_meta_and_local_command_entries_are_not_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, [
                self.entry(
                    "user", "2026-10-23T04:26:42.592Z", isMeta=True,
                    message={"role": "user", "content": "system reminder"},
                ),
                self.entry(
                    "user", "2026-10-23T04:26:43.592Z",
                    origin={"kind": "human"},
                    message={"role": "user", "content": "real question"},
                ),
            ])
            s = panel.parse_session(path, "claude")
            self.assertIsNotNone(s)
            self.assertEqual(s.preview, "real question")


class CommandTests(unittest.TestCase):
    def test_harness_is_detected_for_native_and_npm_claude(self):
        self.assertEqual(
            panel.command_harness("claude --resume abc"), "claude"
        )
        self.assertEqual(
            panel.command_harness(
                "node /opt/homebrew/lib/node_modules/@anthropic-ai/"
                "claude-code/cli.js --resume abc"
            ),
            "claude",
        )
        self.assertEqual(panel.command_harness("pi --session abc"), "pi")

    def test_only_the_agent_blocks_reopening_a_session(self):
        procs = [
            panel.Proc(10, 1, "Python /path/buildlog digest --harness pi --session abc"),
            panel.Proc(11, 1, "grep pi --session abc"),
        ]
        self.assertFalse(panel.external_session_running("abc", [], procs))
        procs.append(panel.Proc(12, 1, "node /usr/local/bin/pi --session abc"))
        self.assertEqual(panel.external_session_pids("abc", [], procs), {12})

    def test_present_session_requires_an_external_writer_for_the_same_session(self):
        target = session("abc-123", 100.0)
        viewer = panel.PaneInfo("%2", "@1", "sassy-code", 20, "other")
        helper = "Python /path/buildlog digest --harness pi --session abc-123"
        request = "pi --mode json -p --no-session -- --session abc-123"
        for harness, command, blocked in (
            ("pi", request, False),
            ("pi", "pi --mode json --no-session -p summarize --session abc-123", False),
            ("pi", "pi --mode json --no-session --my-session abc-123", False),
            ("pi", "claude --resume abc-123", False),
            ("pi", "pi -p -- --session abc-123", False),
            ("pi", "pi -p 'summarize --session abc-123'", False),
            ("pi", "pi -p summarize --session abc-123", True),
            ("pi", "pi --session abc-123 -p explain --no-session please", True),
            ("pi", "pi --session abc-123 --no-session -p summarize", False),
            ("pi", "pi --my-session abc-123", False),
            ("pi", "pi --other--session abc-123", False),
            ("pi", "pi --session abc-123", True),
            ("pi", "pi --session abc", False),  # Ambiguous with abc-999.
            ("pi", "pi --session abc-1", True),
            ("pi", "pi --mode json -p --session=abc-123 summarize", True),
            ("pi", "node -- /bin/pi --session-id abc-123", True),
            ("pi", "pi --session-id=abc-123 -- --no-session", True),
            ("claude", "pi --session-id abc-123", False),
            ("claude", "claude -p 'summarize --resume abc-123'", False),
            ("claude", "claude -p summarize --resume abc-123", True),
            ("claude", "claude --resume abc-123 -p explain --no-session-persistence", True),
            ("claude", "claude --other-r abc-123", False),
            ("claude", "claude -p --no-session-persistence --resume abc-123", False),
            ("claude", "node -r abc-123 /bin/claude -p summarize", False),
            ("claude", "claude -p --resume abc-123 summarize", True),
            ("claude", "claude --resume=abc-123", True),
            ("claude", "claude -r abc-123", True),
            ("claude", "claude -r=abc-123", True),
            ("claude", "claude --session-id=abc-123", True),
        ):
            with self.subTest(command=command, harness=harness):
                target.harness = harness
                groups = [panel.Group(target.cwd, [target, session("abc-999", 90.0)])]
                procs = [panel.Proc(10, 1, helper), panel.Proc(11, 10, request)]
                if command != request:
                    procs.append(panel.Proc(12, 1, command))
                with patch.object(panel.procs, "process_table", return_value=procs), \
                     patch.object(panel.panes, "visible_layout", return_value=("%1", [viewer], "%2")), \
                     patch.object(panel.panes, "spawn_session_pane", return_value="%3") as spawn, \
                     patch.object(panel.actions, "_present_pane", return_value=None), \
                     patch.object(panel.state, "_write_state"), patch.object(panel.core, "clear_attention"):
                    result = panel.present_session(target, groups)
                if blocked:
                    self.assertIn("already running outside", result)
                    spawn.assert_not_called()
                else:
                    self.assertIsNone(result)
                    spawn.assert_called_once_with(target)

    def test_external_pi_short_id_requires_a_unique_match_unless_exact(self):
        first = session("abc-123", 100.0)
        second = session("abc-999", 110.0)
        exact = session("abc", 120.0)
        group = panel.Group(first.cwd, [first])
        procs = [panel.Proc(10, 1, "pi --session abc")]

        def writers(target):
            return panel.external_writer_pids(target, [group], [], procs)

        self.assertEqual(writers(first), {10})
        group.sessions.append(second)
        self.assertEqual(writers(first), set())
        self.assertEqual(writers(second), set())
        group.sessions.append(exact)
        self.assertEqual(writers(exact), {10})
        self.assertEqual(writers(first), set())
        self.assertEqual(writers(second), set())

    def test_harness_mentions_are_not_programs(self):
        for command in (
            "Python /path/buildlog digest --harness pi --session abc",
            "grep pi --session abc",
            "grep /usr/local/bin/claude --resume abc",
            "/usr/bin/grep pattern bin/pi --session abc",
            "/usr/bin/grep pattern bin/claude --resume abc",
            "/bin/echo bin/pi --session abc",
            "/bin/echo bin/claude --resume abc",
            "/bin/echo tools/bin/pi --session abc",
            "env PI_PROFILES_STATE_DIR=/my state echo /my state/bin/pi --session abc",
            "env NAME=value tool --harness claude --session-id abc",
            "bash /tmp/report pi --session abc",
            "sh -lc pi --session abc; exec zsh",
            "node /tmp/report.js pi --session abc",
            "node /tmp/report.js /opt/claude-code/cli.js --resume abc",
            "node /tmp/report.js @anthropic-ai/claude-code/cli.js --resume abc",
            "node /tmp/inspect-claude-code.js --resume abc",
            "echo node /opt/@anthropic-ai/claude-code/cli.js --resume abc",
            "node -e pi --session abc",
            "node --trace-warnings --eval pi --session abc",
            "node --print=code /opt/bin/pi --session abc",
            "node --require /opt/bin/pi /tmp/report.js --session abc",
            "node --require=/tmp/module.js /tmp/report.js bin/pi --session abc",
            "deno eval /opt/claude-code/cli.js --resume abc",
            "bash -p -lc /opt/bin/pi --session abc",
            "bash --rcfile /opt/bin/pi /tmp/report.sh --session abc",
        ):
            with self.subTest(command=command):
                self.assertIsNone(panel.command_harness(command))

    def test_live_agents_block_external_reopen_and_survive_hidden_reaping(self):
        pane = panel.PaneInfo("%1", "@1", panel.BG_SESSION, 10, "abc")
        active = session("abc", 100.0, last_role="user")
        groups = [panel.Group(active.cwd, [active])]
        self.assertFalse(active.is_complete())
        for command, expected in (
            ("node --max-old-space-size=4096 /opt/bin/pi --session abc", "pi"),
            ("node --trace-warnings /usr/local/bin/pi --session abc", "pi"),
            ("node --require /tmp/module.js -- /opt/bin/pi --session abc", "pi"),
            ("deno run -A /opt/claude-code/cli.js --resume abc", "claude"),
            ("bash -p /opt/bin/pi --session abc", "pi"),
            ("bash -o pipefail /opt/bin/pi --session abc", "pi"),
            ("node /opt/node tools/bin/pi --session abc", "pi"),
            ("node /opt/claude tools/bin/pi --session abc", "pi"),
            ("/usr/bin/env PI_PROFILES_STATE_DIR=/my state /my state/bin/pi --session abc", "pi"),
        ):
            with self.subTest(command=command):
                active.harness = expected
                procs = [panel.Proc(10, 1, "/bin/sh"), panel.Proc(11, 10, command)]
                self.assertEqual(panel.command_harness(command), expected)
                self.assertEqual(panel.external_session_pids("abc", [], procs), {11})
                self.assertFalse(panel.external_session_running("abc", [pane], procs))
                self.assertTrue(panel.pane_is_live(pane, procs))
                self.assertEqual(panel.pane_running_session(pane, procs), "abc")
                with mock.patch.object(panel.tmuxctl, "kill_pane") as kill:
                    panel.reap_hidden([pane], groups, procs, {pane.id: 0.0})
                    kill.assert_not_called()

    def test_harness_launchers_and_flattened_ps_paths(self):
        for command, expected in (
            ("/usr/bin/env -u PI_PROFILES_STATE_DIR /opt/bin/pi", "pi"),
            ("env PI_PROFILES_STATE_DIR='/my state' '/my state/bin/pi'", "pi"),
            ("/Users/Some One/bin/pi --session abc", "pi"),
            ("/bin/bash /Users/user's home/custom state/bin/pi", "pi"),
            ("/bin/sh -eu /tmp/bin/claude --resume abc", "claude"),
            ("/usr/bin/node node_modules/@anthropic-ai/claude-code/cli.js", "claude"),
            ("node --no-warnings /usr/local/bin/pi", "pi"),
            ("/usr/bin/env node /opt/My Tools/bin/pi --session abc", "pi"),
            ("bun /opt/@anthropic-ai/claude-code/cli.js", "claude"),
            ("deno run /opt/My Tools/claude-code/cli.js", "claude"),
            ("claude --resume abc --prompt pi", "claude"),
        ):
            with self.subTest(command=command):
                self.assertEqual(panel.command_harness(command), expected)

    def test_a_shell_wrapper_mentioning_claude_is_not_the_agent(self):
        command = "sh -c 'claude --resume abc; exec zsh'"
        self.assertIsNone(panel.command_harness(command))
        self.assertIsNone(
            panel.command_harness("grep claude-code /tmp/log")
        )
        self.assertIsNone(
            panel.command_harness("echo @anthropic-ai/claude-code")
        )

    def test_session_arguments_are_harness_specific(self):
        self.assertEqual(
            panel.session_id_from_command("pi --session abc", "pi"), "abc"
        )
        self.assertEqual(
            panel.session_id_from_command(
                "claude --resume abc", "claude"
            ),
            "abc",
        )
        self.assertEqual(
            panel.session_id_from_command(
                "claude -r abc", "claude"
            ),
            "abc",
        )
        self.assertEqual(
            panel.session_id_from_command(
                "claude --session-id=abc", "claude"
            ),
            "abc",
        )


class SwitchTests(unittest.TestCase):
    def test_handoff_successor_is_followed(self):
        old = session("old", 100.0)
        new = session("new", 200.0, parent=old.path)
        children = panel.session_children({"old": old, "new": new})
        self.assertIs(panel.switched_session(old, children), new)

    def test_chain_of_switches_follows_to_the_newest(self):
        a = session("a", 100.0)
        b = session("b", 200.0, parent=a.path)
        c = session("c", 300.0, parent=b.path)
        children = panel.session_children({"a": a, "b": b, "c": c})
        self.assertIs(panel.switched_session(a, children), c)

    def test_successor_without_new_activity_is_not_followed(self):
        old = session("old", 200.0)
        fork = session("fork", 100.0, parent=old.path)
        children = panel.session_children({"old": old, "fork": fork})
        self.assertIs(panel.switched_session(old, children), old)

    def test_fork_with_copied_history_is_followed(self):
        # `/fork` copies entries with their original timestamps; the fresh
        # header timestamp is what proves the switch happened in the pane.
        old = session("old", 200.0)
        fork = session(
            "fork", 100.0, parent=old.path, created=300.0,
            last_role="user",
        )
        children = panel.session_children({"old": old, "fork": fork})
        self.assertIs(panel.switched_session(old, children), fork)

    def test_completed_stale_branch_is_not_followed(self):
        old = session("old", 200.0)
        branch = session(
            "branch", 100.0, parent=old.path, created=300.0,
            last_role="assistant", stop_reason="stop",
        )
        children = panel.session_children({"old": old, "branch": branch})
        self.assertIs(panel.switched_session(old, children), old)

    def test_successor_held_by_another_pane_is_not_stolen(self):
        old = session("old", 100.0)
        new = session("new", 200.0, parent=old.path)
        children = panel.session_children({"old": old, "new": new})
        self.assertIs(panel.switched_session(old, children, {"new"}), old)

    def test_unrelated_sessions_are_not_followed(self):
        a = session("a", 100.0)
        b = session("b", 200.0)
        # A stale parentSession path that is not in the store is ignored.
        c = session("c", 300.0, parent="/tmp/unknown.jsonl")
        children = panel.session_children({"a": a, "b": b, "c": c})
        self.assertIs(panel.switched_session(a, children), a)
        self.assertIs(panel.switched_session(c, children), c)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class CacheTests(unittest.TestCase):
    def test_unchanged_file_keeps_its_file_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = datetime(
                2026, 10, 23, 4, 26, 42, tzinfo=timezone.utc
            ).timestamp()
            path = Path(tmp) / "s.jsonl"
            path.write_text(
                json.dumps({
                    "type": "session",
                    "id": "cached01",
                    "cwd": "/proj",
                    "timestamp": "2026-10-23T04:26:42.000Z",
                }) + "\n" + json.dumps({
                    "type": "message",
                    "timestamp": "2026-10-23T04:26:42.000Z",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "done"}],
                        "stopReason": "stop",
                    },
                }) + "\n"
            )
            with mock.patch.object(time, "time", return_value=base + 10):
                first = panel.read_session(str(path), "pi")
            with mock.patch.object(time, "time", return_value=base + 1000):
                second = panel.read_session(str(path), "pi")
            # Without a live process a terminal turn is idle at any age; the
            # cache must not invent an "active" window from the clock.
            self.assertEqual(first.status, "idle")
            self.assertEqual(second.status, "idle")
