#!/usr/bin/env python3
"""Session rename: one native title line, read back on the next parse (P3)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.goal_case import GoalStoreCase, panel

CLAUDE_SID = "11111111-2222-3333-4444-555555555555"


def line(obj: dict) -> str:
    return json.dumps(obj) + "\n"


def pi_lines(sid: str = "pi-1", cwd: str = "/p") -> str:
    return line({
        "type": "session", "version": 3, "id": sid, "cwd": cwd,
        "timestamp": "2026-10-23T04:26:00.000Z",
    }) + line({
        "type": "message", "id": "aaaa1111", "parentId": None,
        "timestamp": "2026-10-23T04:26:01.000Z",
        "message": {"role": "user", "content": "start"},
    })


def pi_reply() -> str:
    return line({
        "type": "message", "id": "bbbb2222", "parentId": "aaaa1111",
        "message": {"role": "assistant", "content": "live reply"},
    })


def claude_lines(cwd: str = "/p") -> str:
    return line({
        "type": "user", "sessionId": CLAUDE_SID, "cwd": cwd,
        "timestamp": "2026-10-23T04:26:00.000Z",
        "message": {"role": "user", "content": "start"},
    })


class SessionRenameCase(GoalStoreCase):
    def setUp(self):
        super().setUp()
        self.root = Path(self.tmpdir.name)
        panel.status._PARSE_CACHE.clear()
        self.addCleanup(panel.status._PARSE_CACHE.clear)

    def write(self, name: str, text: str) -> str:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def raw_lines(self, path: str) -> list[str]:
        return Path(path).read_text(encoding="utf-8").splitlines()

    def test_pi_writes_one_session_info_line_and_reads_it_back(self):
        path = self.write("pi.jsonl", pi_lines())
        title = panel.write_title(path, "pi", "  New   title ")
        self.assertEqual(title, "New title")
        entries = [json.loads(x) for x in self.raw_lines(path)]
        info = entries[-1]
        self.assertEqual(info["type"], "session_info")
        self.assertEqual(info["name"], "New title")
        self.assertEqual(info["parentId"], entries[-2]["id"])
        self.assertRegex(info["id"], r"^[0-9a-f]{8}$")
        self.assertNotEqual(info["id"], info["parentId"])
        self.assertTrue(info["timestamp"].endswith("Z"))
        self.assertGreater(panel.iso_to_epoch(info["timestamp"]), 0)
        self.assertEqual(sum(e.get("type") == "session_info" for e in entries), 1)
        session = panel.parse_session(path, "pi")
        self.assertEqual(session.name, "New title")
        self.assertEqual(session.last_ts, panel.iso_to_epoch(entries[1]["timestamp"]))

    def test_pi_reopen_follows_the_active_branch_through_repeated_renames(self):
        before = pi_lines() + line({
            "type": "message", "id": "bbbb2222", "parentId": "aaaa1111",
            "message": {"role": "assistant", "content": "other branch"},
        }) + line({
            "type": "message", "id": "cccc3333", "parentId": "aaaa1111",
            "message": {"role": "assistant", "content": "answer"},
        }) + line({
            "type": "custom", "id": "dddd4444", "parentId": "cccc3333",
        }) + line({"type": "session_info", "name": "Old unlinked title"})
        path = self.write("pi.jsonl", before)
        panel.write_title(path, "pi", "First")
        panel.write_title(path, "pi", "Second")
        self.assertTrue(Path(path).read_bytes().startswith(before.encode()))
        entries = [json.loads(x) for x in self.raw_lines(path)[1:]]
        # Pi resumes at the last entry, walking parentId to the root.
        by_id = {e["id"]: e for e in entries if "id" in e}
        branch = []
        entry = entries[-1]
        while entry:
            branch.append(entry)
            self.assertLessEqual(len(branch), len(entries))
            entry = by_id.get(entry.get("parentId"))
        self.assertEqual([e.get("name") for e in branch[:2]], ["Second", "First"])
        self.assertEqual([e["id"] for e in branch[2:]],
                         ["dddd4444", "cccc3333", "aaaa1111"])

    def test_pi_refuses_an_unreadable_or_unlinked_tail_without_writing(self):
        for tail in ('{"type": "message",', line({"type": "message"})):
            with self.subTest(tail=tail):
                before = pi_lines() + tail
                path = self.write("pi.jsonl", before)
                with self.assertRaises(panel.TitleError):
                    panel.write_title(path, "pi", "New title")
                self.assertEqual(Path(path).read_text(), before)

    def test_pi_refuses_a_change_during_the_scan_without_appending(self):
        path = self.write("pi.jsonl", pi_lines())
        reply = pi_reply()

        def append_before_check(size):
            with open(path, "a") as live:
                live.write(reply)
            return "cccc3333"

        with mock.patch.object(panel.parsers.secrets, "token_hex", append_before_check):
            with self.assertRaisesRegex(panel.TitleError, "changed"):
                panel.write_title(path, "pi", "New title")
        self.assertEqual(Path(path).read_text(), pi_lines() + reply)

    def test_pi_displaced_append_never_publishes_a_stale_leaf(self):
        path = self.write("pi.jsonl", pi_lines())
        write = os.write

        def race(fd, data):
            with open(path, "a") as live:
                live.write(pi_reply())
            return write(fd, data)

        with mock.patch.object(os, "write", side_effect=race):
            with self.assertRaisesRegex(panel.TitleError, "changed"):
                panel.write_title(path, "pi", "New title")
        self.assertEqual(Path(path).read_text().rstrip(), (pi_lines() + pi_reply()).rstrip())
        panel.write_title(path, "pi", "New title")
        self.assertEqual(json.loads(self.raw_lines(path)[-1])["parentId"], "bbbb2222")

    def test_pi_sibling_during_publication_is_not_silent_success(self):
        path = self.write("pi.jsonl", pi_lines())
        pwrite = os.pwrite

        def race(fd, data, offset):
            n = pwrite(fd, data, offset)
            with open(path, "a") as live:
                live.write(pi_reply())
            return n

        with mock.patch.object(os, "pwrite", side_effect=race):
            with self.assertRaisesRegex(panel.TitleError, "title written but session changed"):
                panel.write_title(path, "pi", "New title")
        title, reply = map(json.loads, self.raw_lines(path)[-2:])
        self.assertEqual(reply, json.loads(pi_reply()))
        self.assertEqual(title["parentId"], reply["parentId"])

    def test_pi_short_writes_leave_no_fragment_or_lost_live_reply(self):
        for operation in ("write", "pwrite"):
            with self.subTest(operation=operation):
                path = self.write("pi.jsonl", pi_lines())
                write = getattr(os, operation)

                def short(fd, data, *args):
                    if partial.call_count > 1:
                        return write(fd, data, *args)
                    n = write(fd, data[:17], *args)
                    with open(path, "a") as live:
                        live.write(pi_reply())
                    return n

                with mock.patch.object(os, operation, side_effect=short) as partial:
                    with self.assertRaisesRegex(panel.TitleError, "incomplete"):
                        panel.write_title(path, "pi", "New title")
                raw = Path(path).read_bytes()
                self.assertTrue(raw.startswith(pi_lines().encode()))
                self.assertTrue(raw.endswith(pi_reply().encode()))
                self.assertEqual([json.loads(x) for x in raw.splitlines() if x.strip()],
                                 [json.loads(x) for x in (pi_lines() + pi_reply()).splitlines()])

    def test_installed_pi_reopens_context_and_live_writer_keeps_its_parent(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("requires Node and Pi's SessionManager")
        install = Path.home() / ".pi/agent/install"
        version = install / "current-version"
        candidates = []
        if os.environ.get("PI_SESSION_MANAGER"):
            candidates.append(Path(os.environ["PI_SESSION_MANAGER"]))
        if version.is_file():
            modules = install / "releases" / version.read_text().strip() / "node_modules"
            candidates.append(modules / "@earendil-works/pi-coding-agent/dist/core/session-manager.js")
        if pi := shutil.which("pi"):
            candidates.append(Path(pi).resolve().parent / "core/session-manager.js")
        manager = next((p for p in candidates if p.is_file()), None)
        if not manager:
            self.skipTest("set PI_SESSION_MANAGER to Pi's dist/core/session-manager.js")

        path = self.write("pi.jsonl", pi_lines(cwd=str(self.root)) + pi_reply())
        script = """
            import { execFileSync } from 'node:child_process';
            import { dirname } from 'node:path';
            const [module, path, python] = process.argv.slice(1);
            const { SessionManager } = await import(module);
            const open = () => SessionManager.open(path, dirname(path));
            const live = open();
            const before = live.buildSessionContext();
            execFileSync(python, ['-c',
                'import sys; from panel.parsers import write_title; write_title(sys.argv[1], "pi", "New title")', path]);
            const renamed = open();
            live.appendMessage({role: 'user', content: 'follow-up', timestamp: Date.now()});
            const reopened = open();
            console.log(JSON.stringify({before, after: renamed.buildSessionContext(),
                name: renamed.getSessionName(), finalName: reopened.getSessionName(),
                final: reopened.buildSessionContext(), branch: reopened.getBranch().map(e => e.id)}));
        """
        output = subprocess.check_output(
            [node, "--input-type=module", "-e", script, manager.resolve().as_uri(), path, sys.executable],
            cwd=Path(__file__).resolve().parents[1], timeout=15,
            env={**os.environ, "PI_CODING_AGENT_DIR": str(self.root)})
        result = json.loads(output)
        self.assertEqual(result["before"], result["after"])
        self.assertEqual(result["name"], "New title")
        self.assertEqual(result["finalName"], "New title")
        self.assertEqual([m["content"] for m in result["final"]["messages"]],
                         ["start", "live reply", "follow-up"])
        title, followup = map(json.loads, self.raw_lines(path)[-2:])
        self.assertEqual(title["parentId"], followup["parentId"])
        self.assertNotIn(title["id"], result["branch"])

    def test_claude_writes_one_custom_title_line_and_reads_it_back(self):
        path = self.write("claude.jsonl", claude_lines())
        panel.write_title(path, "claude", "Claude name")
        entries = [json.loads(x) for x in self.raw_lines(path)]
        self.assertEqual(
            entries[-1], {"type": "custom-title", "customTitle": "Claude name"}
        )
        self.assertEqual(sum(e.get("type") == "custom-title" for e in entries), 1)
        self.assertEqual(panel.parse_session(path, "claude").name, "Claude name")

    def test_leading_newline_only_when_the_file_lacks_one(self):
        ended = self.write("ended.jsonl", pi_lines())
        panel.write_title(ended, "pi", "one")
        broken = self.write("broken.jsonl", pi_lines().rstrip("\n"))
        panel.write_title(broken, "pi", "two")
        self.assertEqual(Path(ended).read_bytes().count(b"session_info"), 1)
        self.assertNotIn(b"}\n\n{", Path(ended).read_bytes())
        self.assertIn(b'}\n{"type": "session_info"', Path(broken).read_bytes())
        self.assertNotIn(b"}\n\n{", Path(broken).read_bytes())
        self.assertEqual(len(self.raw_lines(broken)), 3)

    def test_live_mid_turn_session_rename_invalidates_the_parse_cache(self):
        path = self.write("live.jsonl", claude_lines())
        before = panel.read_session(path, "claude")
        self.assertTrue(panel.pending_turn(before))
        panel.write_title(path, "claude", "Mid turn")
        after = panel.read_session(path, "claude")
        self.assertEqual(after.name, "Mid turn")
        self.assertTrue(panel.pending_turn(after))

    def test_empty_and_whitespace_titles_refuse(self):
        path = self.write("pi.jsonl", pi_lines())
        before = Path(path).read_bytes()
        for title in ("", "   ", "\n\t "):
            with self.assertRaises(panel.TitleError):
                panel.write_title(path, "pi", title)
        self.assertEqual(Path(path).read_bytes(), before)

    def test_missing_or_unknown_refuses(self):
        with self.assertRaises(panel.TitleError):
            panel.write_title(str(self.root / "nope.jsonl"), "pi", "x")
        path = self.write("pi.jsonl", pi_lines())
        with self.assertRaises(panel.TitleError):
            panel.write_title(path, "other", "x")

    def test_command_renames_and_keeps_the_session_row(self):
        path = self.write("pi.jsonl", pi_lines())
        s = panel.parse_session(path, "pi")
        g = panel.Group("/p", [s])
        row = ("session", g, s)
        self.assertEqual(panel.rename_prefill(row), ("session rename ", ""))
        msg, key = panel.apply_command(
            "session rename  New   name ", row, [g], set()
        )
        self.assertIn("renamed session to 'New name'", msg)
        self.assertEqual(key, ("session", "pi-1", "/p"))
        self.assertEqual(panel.parse_session(path, "pi").name, "New name")
        self.assertFalse((self.root / "state" / "goals.json").exists())

    def test_prefill_stays_blank_with_a_real_title(self):
        path = self.write(
            "titled.jsonl",
            pi_lines() + line({"type": "session_info", "name": "A real title"}),
        )
        s = panel.parse_session(path, "pi")
        g = panel.Group("/p", [s])
        self.assertEqual(s.name, "A real title")
        self.assertEqual(
            panel.rename_prefill(("session", g, s)), ("session rename ", "")
        )

    def test_command_refuses_empty_name_without_writing(self):
        path = self.write("pi.jsonl", pi_lines())
        s = panel.parse_session(path, "pi")
        g = panel.Group("/p", [s])
        before = Path(path).read_bytes()
        for typed in ("session rename", "session rename    "):
            msg, key = panel.apply_command(typed, ("session", g, s), [g], set())
            self.assertIn("needs a name", msg)
            self.assertIsNone(key)
        self.assertEqual(Path(path).read_bytes(), before)

    def test_command_needs_a_session_row(self):
        msg, key = panel.apply_command("session rename x", None, [], set())
        self.assertIn("highlight a session", msg)
        self.assertIsNone(key)

    def test_goal_rename_prefill_is_blank_too(self):
        goal = panel.Goal(id="g1", name="Goal A", created=1.0)
        g = panel.Group("/p", [], [goal])
        self.assertEqual(
            panel.rename_prefill(("goal", g, goal)), ("goal rename ", "")
        )
        self.assertEqual(
            panel.rename_prefill(("group", g, None)), ("", panel.NO_GOAL_ROW)
        )


if __name__ == "__main__":
    unittest.main()
