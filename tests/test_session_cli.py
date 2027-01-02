"""Session commands from the shell and the prompt, and who the caller is."""
from __future__ import annotations

import json
import os
import shutil
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.goal_case import panel
from tests.test_cli import CliCase, records

HERE = "/work/app"
OTHER = "/work/other"
PI = "0199aaaa-1111-7000-8000-000000000001"
PI_TWIN = "0199aaaa-2222-7000-8000-000000000002"
CLAUDE = "c1a0de00-2222-3333-4444-555555555555"
FAR = "fa000000-2222-3333-4444-555555555555"


def stamp(second: int) -> str:
    return f"2026-10-23T04:26:{second:02d}.000Z"


class SessionCase(CliCase):
    """Temp transcript stores, and a faked pane and process table."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.tmpdir.name)
        self.pi_dir = self.root / "pi" / "--work-app--"
        self.claude_dir = self.root / "claude" / "-work-app"
        self.panes: list = []
        self.procs: list = []
        for owner, name, value in (
            (panel.core, "PI_SESSIONS_DIR", str(self.root / "pi")),
            (panel.core, "CLAUDE_SESSIONS_DIR", str(self.root / "claude")),
            (panel.tmuxctl, "layout_panes", lambda window="": self.panes),
            (panel.procs, "process_table", lambda *a: self.procs),
        ):
            patcher = mock.patch.object(owner, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        panel.status._PARSE_CACHE.clear()
        self.addCleanup(panel.status._PARSE_CACHE.clear)
        self.pi_path = self.pi(PI, "Pi work")
        self.claude_path = self.claude(CLAUDE, "Claude work")
        self.sessions_file = Path(panel.state.STATE_DIR) / "sessions.json"

    def pi(self, sid, title, cwd=HERE, second=0, parent="") -> Path:
        self.pi_dir.mkdir(parents=True, exist_ok=True)
        path = self.pi_dir / f"2026-10-23T04-26-{second:02d}-000Z_{sid}.jsonl"
        header = {"type": "session", "version": 3, "id": sid, "cwd": cwd,
                  "timestamp": stamp(second)}
        if parent:
            header["parentSession"] = str(parent)
        path.write_text("".join(json.dumps(e) + "\n" for e in (
            header,
            {"type": "message", "id": "aaaa1111", "parentId": None,
             "timestamp": stamp(second + 1),
             "message": {"role": "user", "content": title}},
        )))
        return path

    def claude(self, sid, title, cwd=HERE) -> Path:
        self.claude_dir.mkdir(parents=True, exist_ok=True)
        path = self.claude_dir / f"{sid}.jsonl"
        path.write_text(json.dumps({
            "type": "user", "sessionId": sid, "cwd": cwd,
            "timestamp": stamp(0),
            "message": {"role": "user", "content": title},
        }) + "\n")
        return path

    def in_pane(self, tag="", command="", pane="%7"):
        os.environ["TMUX_PANE"] = pane
        self.panes = [panel.PaneInfo(pane, "@1", "sassy-code", 100, tag)]
        self.procs = [panel.Proc(100, 1, "zsh")]
        if command:
            self.procs.append(panel.Proc(101, 100, command))

    def reply(self, path: Path, stop: str = "", second: int = 40) -> None:
        """Append an assistant turn; with no *stop* it ends the turn."""
        claude = path.parent == self.claude_dir
        message = {"role": "assistant", "content": []}
        if claude:
            message["stop_reason"] = stop or "end_turn"
        else:
            message["stopReason"] = stop or "stop"
        entry = {"type": "assistant" if claude else "message",
                 "timestamp": stamp(second), "message": message}
        with path.open("a") as f:
            f.write(json.dumps(entry) + "\n")

    def register(self, sid: str, pid: int = 101) -> None:
        """A Claude live-registry record, beside the temp transcript store."""
        directory = self.root / "sessions"
        directory.mkdir(exist_ok=True)
        (directory / f"{pid}.json").write_text(json.dumps({"sessionId": sid}))

    def goals_of(self, sid: str, project: str = HERE) -> list[str]:
        return [g.name for g in records(project).values() if sid in g.sessions]

    def loose(self) -> list[str]:
        if not self.file.exists():
            return []
        return json.loads(self.file.read_text()).get("loose", {}).get(HERE, [])

    def done_ids(self) -> list[str]:
        if not self.sessions_file.exists():
            return []
        return list(json.loads(self.sessions_file.read_text())["sessions"])


class VerbTests(SessionCase):
    def setUp(self):
        super().setUp()
        self.goal = panel.create_goal(HERE, "Goal")
        self.slice = panel.create_slice(HERE, self.goal.id, "Slice")

    def test_move_to_goal_slice_and_loose(self):
        gid, sid = self.goal.id, self.slice.id
        for session in (PI, CLAUDE):
            who = ("session", "move", "--session", session)
            line = self.ok(*who, "--goal", "goal")
            self.assertIn(f'to goal "Goal" ({gid})', line)
            self.assertEqual(self.goals_of(session), ["Goal"])
            self.assertTrue(self.ok(*who, "--goal", gid).startswith(
                "no change: "))
            line = self.ok(*who, "--goal", "Goal", "--slice", "Slice")
            self.assertIn(f'to slice "Slice" ({sid}) in goal "Goal"', line)
            self.assertEqual(self.goals_of(session), ["Slice"])
            self.assertIn("to loose", self.ok(*who, "--loose"))
            self.assertEqual(self.goals_of(session), [])
            self.assertIn(session, self.loose())
            before = self.file.stat().st_mtime_ns
            self.assertIn("is already loose", self.ok(*who, "--loose"))
            self.assertEqual(self.file.stat().st_mtime_ns, before)
            self.ok(*who, "--slice", sid)
            self.assertEqual(self.goals_of(session), ["Slice"])

    def test_move_json_reopens_only_the_target(self):
        panel.set_goal_done(HERE, self.goal.id, True)
        panel.set_goal_done(HERE, self.slice.id, True)
        data = json.loads(self.ok(
            "session", "move", "--session", PI, "--slice", self.slice.id,
            "--json",
        ))
        self.assertEqual(data, {
            "ok": True, "action": "session move", "changed": True,
            "project": HERE,
            "goal": {"id": self.goal.id, "name": "Goal", "done": True},
            "slice": {"id": self.slice.id, "name": "Slice", "done": False},
            "session": {"id": PI, "title": "Pi work", "harness": "pi",
                        "project": HERE},
        })

    def test_move_refusals(self):
        far = panel.create_goal(OTHER, "Far")
        who = ("session", "move", "--session", PI)
        for argv, expected in (
            ((), "needs --goal G or --loose"),
            (("--loose", "--goal", "Goal"), "not both"),
            (("--goal", "Far"), 'available: "Goal"'),
            (("--goal", far.id), "a move stays inside"),
            (("--goal", self.slice.id), "is a slice"),
            (("--slice", "Slice"), "--goal G --slice S"),
            (("--loose", "--project", OTHER), "is in project " + HERE),
            (("--loose", "extra"), "unexpected words"),
        ):
            self.assertIn(expected, self.refused(*who, *argv), argv)
        self.assertIn(
            "to loose", self.ok(*who, "--loose", "--project", HERE)
        )

    def test_rename_writes_each_harness_title(self):
        for sid, path, harness in (
            (PI, self.pi_path, "pi"), (CLAUDE, self.claude_path, "claude")
        ):
            line = self.ok("session", "rename", "--session", sid, "New",
                           " name ")
            self.assertEqual(line, f'renamed session to "New name" ({sid})')
            self.assertEqual(
                panel.parse_session(str(path), harness).name, "New name"
            )
            before = path.read_bytes()
            self.assertTrue(self.ok(
                "session", "rename", "New name", "--session", sid
            ).startswith("no change: "))
            self.assertEqual(path.read_bytes(), before)
            for bad, expected in (((), "needs a name"),
                                  (("bad\udcff",), "not valid UTF-8")):
                self.assertIn(expected, self.refused(
                    "session", "rename", "--session", sid, *bad))
            self.assertEqual(path.read_bytes(), before)
        data = json.loads(self.ok(
            "session", "rename", "Third", "--session", PI, "--json"))
        self.assertEqual(data["session"]["title"], "Third")
        self.assertEqual((data["goal"], data["slice"]), (None, None))

    def test_done_and_reopen_repeat_safely(self):
        who = ("--session", CLAUDE)
        self.assertIn("is already open",
                      self.ok("session", "reopen", *who))
        self.assertEqual(
            self.ok("session", "done", *who),
            f'marked done session "Claude work" ({CLAUDE})',
        )
        before = self.sessions_file.read_text()
        self.assertIn("is already done", self.ok("session", "done", *who))
        self.assertEqual(self.sessions_file.read_text(), before)
        data = json.loads(self.ok("session", "reopen", *who, "--json"))
        self.assertEqual((data["action"], data["changed"]),
                         ("session reopen", True))
        self.assertEqual(self.done_ids(), [])

    def test_a_mark_older_than_the_activity_counts_as_open(self):
        with mock.patch.object(panel.state.time, "time", return_value=1.0):
            self.ok("session", "done", "--session", PI)
        self.assertIn("is already open",
                      self.ok("session", "reopen", "--session", PI))
        self.assertIn("marked done",
                      self.ok("session", "done", "--session", PI))
        self.assertIn("already done",
                      self.ok("session", "done", "--session", PI))

    def test_done_needs_a_named_session(self):
        self.in_pane(PI, "pi --session " + PI)
        os.environ["SASSY_CODE_SESSION"] = PI
        err = self.refused("session", "done")
        self.assertIn("needs --session", err)
        self.assertIn("reopens on its next output", err)
        self.assertEqual(self.done_ids(), [])

    def test_unreadable_sessions_store(self):
        self.sessions_file.write_text("{")
        err = self.refused("session", "done", "--session", PI)
        self.assertEqual(err, panel.SESSIONS_UNREADABLE.strip())


class AddressTests(SessionCase):
    def test_prefix_ambiguity_and_exact_id(self):
        self.assertIn(PI, self.ok("session", "done", "--session", "0199"))
        self.pi(PI_TWIN, "Twin")
        err = self.refused("session", "reopen", "--session", "0199")
        self.assertIn(f"{PI}, {PI_TWIN}", err)
        self.assertIn(PI_TWIN, self.ok(
            "session", "done", "--session", "0199aaaa-2"))
        # An exact id wins over a longer one it prefixes.
        self.claude(PI[:-1] + "x", "unrelated")
        self.pi(PI + "-more", "Longer", second=5)
        self.assertIn(f"({PI})", self.ok("session", "reopen", "--session", PI))

    def test_many_matches_are_counted(self):
        for n in range(12):
            self.pi(f"aaaa-{n:02d}", "x")
        self.assertIn(
            "and 2 more",
            self.refused("session", "done", "--session", "aaaa"),
        )

    def test_unknown_ids_and_titles_are_refused(self):
        for ref in ("nope", "Pi work"):
            self.assertIn(
                f"no session with id '{ref}'",
                self.refused("session", "done", "--session", ref),
            )

    def test_only_the_match_is_parsed(self):
        parsed = []
        real = panel.parsers.parse_session

        def spy(path, harness="pi"):
            parsed.append(path)
            return real(path, harness)

        with mock.patch.object(panel.parsers, "parse_session", spy):
            self.ok("session", "done", "--session", "c1a0")
        self.assertEqual(set(parsed), {str(self.claude_path)})


class CallerTests(SessionCase):
    def moved(self, *argv) -> str:
        """The id `session rename` with no --session acted on."""
        data = json.loads(self.ok("session", "reopen", "--json", *argv))
        return data["session"]["id"]

    def test_pane_then_env_then_refusal(self):
        self.assertIn("pass --session ID",
                      self.refused("session", "reopen"))
        os.environ["SASSY_CODE_SESSION"] = CLAUDE
        self.assertEqual(self.moved(), CLAUDE)
        self.in_pane(PI, "pi --session " + PI)
        self.assertEqual(self.moved(), PI)
        # A pane with no agent left, or an unknown pane, gives no answer.
        self.in_pane(PI)
        self.assertEqual(self.moved(), CLAUDE)
        os.environ["TMUX_PANE"] = "%99"
        self.assertEqual(self.moved(), CLAUDE)
        os.environ["SASSY_CODE_SESSION"] = "c1a0"
        self.assertIn("pass --session ID",
                      self.refused("session", "reopen"))

    def test_command_line_alone_identifies_an_untagged_pane(self):
        self.in_pane("", "claude --resume " + CLAUDE)
        self.assertEqual(self.moved(), CLAUDE)

    def test_empty_snapshot_is_unknown_so_the_tag_answers(self):
        self.in_pane(PI)
        self.procs = []
        self.assertEqual(self.moved(), PI)

    def test_ambiguous_command_line_prefix_is_not_guessed(self):
        self.pi(PI_TWIN, "Twin")
        self.in_pane("", "pi --session 0199")
        self.assertIn("pass --session ID",
                      self.refused("session", "reopen"))

    def test_follows_an_in_process_switch(self):
        child = self.pi("child-1", "Handoff", second=10, parent=self.pi_path)
        self.pi("child-2", "Handoff again", second=20, parent=child)
        self.pi("stranger", "Unrelated", second=30)
        self.reply(self.pi_path, second=5)  # the turn that was switched from
        self.in_pane(PI, "pi --session " + PI)
        self.assertEqual(self.moved(), "child-2")

    def unconfirmed(self) -> str:
        err = self.refused("session", "reopen")
        self.assertIn("could not be confirmed as the caller", err)
        self.assertIn("pass --session ID", err)
        return err

    def test_registry_follows_a_claude_clear(self):
        self.claude(FAR, "After clear")
        self.in_pane(CLAUDE, "claude --resume " + CLAUDE)
        self.register(FAR)
        self.assertEqual(self.moved(), FAR)
        # A registered session with no transcript never falls back to the tag.
        self.register("0" + FAR[1:])
        self.unconfirmed()

    def test_no_registry_record_and_an_idle_session_is_refused(self):
        self.reply(self.claude_path)
        self.in_pane(CLAUDE, "claude --resume " + CLAUDE)
        self.assertIn(CLAUDE, self.unconfirmed())

    def test_pi_new_leaves_the_tag_on_an_idle_session(self):
        self.reply(self.pi_path)
        self.pi(PI_TWIN, "After new", second=50)
        self.in_pane(PI, "pi --session " + PI)
        self.assertIn(PI, self.unconfirmed())
        # The launch id does not stand in for the pane's answer.
        os.environ["SASSY_CODE_SESSION"] = PI_TWIN
        self.assertIn(PI, self.unconfirmed())

    def test_parent_and_child_both_mid_turn_are_ambiguous(self):
        self.reply(self.pi_path, "toolUse")
        self.pi("child-1", "Subagent", second=50, parent=self.pi_path)
        self.in_pane(PI, "pi --session " + PI)
        os.environ["SASSY_CODE_SESSION"] = PI
        self.assertIn(f"{PI} or child-1", self.unconfirmed())

    def test_idle_exported_id_is_refused(self):
        self.reply(self.claude_path)
        os.environ["SASSY_CODE_SESSION"] = CLAUDE
        self.assertIn(CLAUDE, self.unconfirmed())

    def test_exported_id_the_file_disagrees_with_is_refused(self):
        self.claude_path.rename(self.claude_dir / f"{FAR}.jsonl")
        os.environ["SASSY_CODE_SESSION"] = FAR
        self.assertIn(FAR, self.unconfirmed())

    def test_goal_command_parses_only_the_caller(self):
        self.claude(FAR, "Far away", cwd=OTHER)
        caller = self.pi(PI_TWIN, "Caller", cwd=OTHER, second=5)
        self.pi("stranger", "Unrelated", second=30)
        parsed = []
        real = panel.parsers.parse_session

        def spy(path, harness="pi"):
            parsed.append(path)
            return real(path, harness)

        self.in_pane(PI_TWIN, "pi --session " + PI_TWIN)
        with mock.patch.object(panel.parsers, "parse_session", spy):
            self.assertIn(f"in project {OTHER}",
                          self.ok("goal", "create", "G"))
        self.assertEqual(set(parsed), {str(caller)})

    def test_unconfirmed_caller_needs_a_project(self):
        panel.create_goal(HERE, "Seed")
        commands = (
            ("goal", "create", "G"),
            ("slice", "create", "--goal", "Seed", "S"),
            ("list",),
        )
        for ambiguous in (False, True):  # idle, then two mid-turn candidates
            if ambiguous:
                self.pi("child-1", "Subagent", second=50, parent=self.pi_path)
            self.reply(self.pi_path, "toolUse" if ambiguous else "")
            self.in_pane(PI, "pi --session " + PI)
            for argv in commands:
                err = self.refused(*argv)
                self.assertIn("calling session could not be confirmed", err)
                self.assertIn("pass --project DIR", err)
        self.assertIn("G", self.ok(
            "goal", "create", "--project", HERE, "G"))
        self.ok("slice", "create", "--project", HERE, "--goal", "Seed", "S")
        self.assertIn("Seed", self.ok("list", "--project", HERE))
        self.assertIn("Seed", self.ok("list", "--all"))
        data = json.loads(self.run_cli("goal", "create", "J", "--json")[2])
        self.assertEqual((data["ok"], data["changed"]), (False, False))

    def test_no_calling_session_uses_the_working_directory(self):
        self.assertIn(f"in project {OTHER}",
                      self.ok("goal", "create", "G", cwd=OTHER))
        self.ok("slice", "create", "--goal", "G", "S", cwd=OTHER)
        self.assertEqual(self.ok("list", cwd=OTHER).splitlines()[0], OTHER)

    def test_project_of_the_caller_is_the_default(self):
        self.claude(FAR, "Far away", cwd=OTHER)
        panel.create_goal(HERE, "Seed")
        self.in_pane(FAR, "claude --resume " + FAR)
        self.assertIn(f"in project {OTHER}", self.ok("goal", "create", "G"))
        self.assertIn("G", records(OTHER))
        self.assertIn(f"in project {HERE}", self.ok(
            "goal", "create", "H", "--project", HERE))
        self.assertIn("moved", self.ok("session", "move", "--goal", "G"))
        self.assertEqual(self.goals_of(FAR, OTHER), ["G"])
        self.assertEqual(self.ok("list").splitlines()[0], OTHER)
        # A named session acts in its own project, not the caller's.
        self.assertIn(PI, self.ok(
            "session", "move", "--session", PI, "--goal", "H"))
        self.assertEqual(self.goals_of(PI), ["H"])


class PromptTests(SessionCase):
    def setUp(self):
        super().setUp()
        self.goal = panel.create_goal(HERE, "Goal")
        s = panel.parse_session(str(self.pi_path), "pi")
        self.group = panel.Group(HERE, [s])
        panel.attach_goals([self.group])
        self.row = ("session", self.group, s)
        self.key = ("session", PI, HERE)

    def command(self, line, row, collapsed=None):
        return panel.apply_command(
            line, row, [self.group], set() if collapsed is None else collapsed
        )

    def test_highlighted_session(self):
        collapsed = {HERE}
        self.assertEqual(
            self.command("session move --goal Goal", self.row, collapsed),
            (" moved 'Pi work' to 'Goal' ", self.key),
        )
        self.assertEqual(collapsed, set())
        self.assertEqual(self.group.goals[0].sessions, [PI])
        self.assertEqual(
            self.command("session move --goal Goal", self.row),
            (" no change: 'Pi work' is already in 'Goal' ", self.key),
        )
        self.assertEqual(
            self.command("session done", self.row),
            (" done: 'Pi work' ", self.key),
        )
        self.assertEqual(
            self.command("session done", self.row),
            (" no change: 'Pi work' is already done ", self.key),
        )
        self.assertEqual(
            self.command("session reopen", self.row),
            (" reopened: 'Pi work' ", self.key),
        )
        self.assertEqual(
            self.command("session rename -- --all the things", self.row),
            (" renamed session to '--all the things' ", self.key),
        )

    def test_named_session_wins(self):
        goal_row = ("goal", self.group, self.goal)
        for row in (self.row, goal_row, None):
            message, key = self.command(
                "session move --session c1a0 --loose", row
            )
            self.assertEqual(key, ("session", CLAUDE, HERE), message)
        message, key = self.command(
            f"session rename Named --session={CLAUDE}", self.row
        )
        self.assertEqual(message, " renamed session to 'Named' ")
        self.command(f"session done --session {CLAUDE}", goal_row)
        self.assertEqual(self.done_ids(), [CLAUDE])

    def test_wrong_kind_row_is_refused(self):
        before = self.file.read_text()
        for verb, words in (("move --loose", "move it"),
                            ("rename x", "rename it"),
                            ("done", "mark it done"),
                            ("reopen", "reopen it")):
            for row in (("goal", self.group, self.goal), None):
                self.assertEqual(
                    self.command(f"session {verb}", row),
                    (f" highlight a session to {words} ", None),
                )
        self.assertEqual(self.file.read_text(), before)
        self.assertEqual(self.done_ids(), [])


if __name__ == "__main__":
    unittest.main()
