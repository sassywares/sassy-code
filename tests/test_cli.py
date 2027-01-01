"""The command line (`main <noun> <verb>`) and the prompt's done/reopen verbs."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.goal_case import GoalStoreCase, panel, run_command, session
from tests.panel_loader import ROOT

HERE = "/work/app"
OTHER = "/work/other"


def records(project: str = HERE) -> dict:
    """Goals and slices as stored, by name."""
    panel.state._goals_cache = None
    return {g.name: g for g in panel.load_goals()[0].get(project, [])}


class CliCase(GoalStoreCase):
    def setUp(self):
        super().setUp()
        # No calling session: the real pane and transcripts stay out of reach.
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("TMUX_PANE", "SASSY_CODE_SESSION"):
            os.environ.pop(name, None)

    def run_cli(self, *argv: str, cwd: str = HERE) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = panel.cli.run(list(argv), cwd)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv: str, **kw) -> str:
        code, out, err = self.run_cli(*argv, **kw)
        self.assertEqual((code, err), (0, ""), argv)
        return out.rstrip("\n")

    def refused(self, *argv: str, **kw) -> str:
        before = self.file.read_text() if self.file.exists() else None
        code, out, err = self.run_cli(*argv, **kw)
        self.assertEqual((code, out), (1, ""), argv)
        self.assertEqual(err.count("\n"), 1, err)
        after = self.file.read_text() if self.file.exists() else None
        self.assertEqual(after, before, argv)
        return err.rstrip("\n")


class GoalCommandTests(CliCase):
    def setUp(self):
        super().setUp()
        # Goal and slice commands must never read a transcript.
        for owner, name in (
            (panel.status, "load_groups"),
            (panel.status, "session_files"),
            (panel.parsers, "parse_session"),
        ):
            patcher = mock.patch.object(
                owner, name, side_effect=AssertionError("transcripts read")
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_create_rename_done_reopen_by_name_and_id(self):
        line = self.ok("goal", "create", "Auth", "rewrite")
        gid = records()["Auth rewrite"].id
        self.assertEqual(
            line, f'created goal "Auth rewrite" ({gid}) in project {HERE}'
        )
        line = self.ok("slice", "create", "--goal", "auth REWRITE", "Phase one")
        sid = records()["Phase one"].id
        self.assertEqual(records()["Phase one"].parent, gid)
        self.assertEqual(
            line,
            f'created slice "Phase one" ({sid}) in goal "Auth rewrite" ({gid})'
            f" in project {HERE}",
        )
        self.ok("goal", "rename", "--goal", gid, "API:", "v2")
        self.assertIn("API: v2", records())
        self.ok("slice", "rename", "--goal", "API: v2",
                "--slice", "phase ONE", "Step")
        self.assertEqual(records()["Step"].id, sid)
        for address in (("--goal", "API: v2", "--slice", "Step"),
                        ("--slice", sid),
                        ("--goal", gid, "--slice", sid)):
            self.assertIn(sid, self.ok("slice", "done", *address))
            self.assertTrue(records()["Step"].done)
            self.assertTrue(records()["Step"].collapsed)
            self.ok("slice", "reopen", *address)
            self.assertFalse(records()["Step"].done)
            self.assertFalse(records()["Step"].collapsed)
        for value in ("API: v2", gid):
            self.ok("goal", "done", f"--goal={value}")
            self.assertTrue(records()["API: v2"].done)
            self.ok("goal", "reopen", "--goal", value)
            self.assertFalse(records()["API: v2"].done)

    def test_repeats_say_no_change_and_write_nothing(self):
        self.ok("goal", "create", "G")
        self.ok("slice", "create", "--goal", "G", "S")
        for argv in (("goal", "reopen", "--goal", "G"),
                     ("slice", "reopen", "--goal", "G", "--slice", "S"),
                     ("goal", "rename", "--goal", "G", "G"),
                     ("slice", "rename", "--goal", "G", "--slice", "S", "S")):
            before = self.file.stat().st_mtime_ns
            self.assertTrue(self.ok(*argv).startswith("no change: "), argv)
            self.assertEqual(self.file.stat().st_mtime_ns, before, argv)
        self.ok("goal", "done", "--goal", "G")
        # Expanding a done goal is view state; a repeated done leaves it.
        panel.set_goal_collapsed(HERE, records()["G"].id, False)
        self.assertIn("is already done", self.ok("goal", "done", "--goal", "G"))
        self.assertFalse(records()["G"].collapsed)
        data = json.loads(self.ok("goal", "done", "--goal", "G", "--json"))
        self.assertEqual((data["ok"], data["changed"]), (True, False))

    def test_json_shape(self):
        data = json.loads(self.ok("--json", "goal", "create", "G"))
        gid = records()["G"].id
        self.assertEqual(data, {
            "ok": True, "action": "goal create", "changed": True,
            "project": HERE,
            "goal": {"id": gid, "name": "G", "done": False}, "slice": None,
            "session": None,
        })
        data = json.loads(
            self.ok("slice", "create", "--goal", "G", "S", "--json")
        )
        self.assertEqual(data["goal"]["id"], gid)
        self.assertEqual(
            data["slice"],
            {"id": records()["S"].id, "name": "S", "done": False},
        )
        code, out, err = self.run_cli("goal", "done", "--goal", "x", "--json")
        self.assertEqual((code, out), (1, ""))
        data = json.loads(err)
        self.assertEqual(
            (data["ok"], data["action"], data["changed"]),
            (False, "goal done", False),
        )
        self.assertIn("available", data["error"])

    def test_unknown_names_list_the_available_ones(self):
        self.ok("goal", "create", "Alpha")
        self.ok("goal", "create", "Beta")
        self.ok("slice", "create", "--goal", "Alpha", "One")
        for argv in (("goal", "done", "--goal", "Alhpa"),
                     ("slice", "create", "--goal", "Alhpa", "x"),
                     ("goal", "rename", "--goal", "Alhpa", "x")):
            err = self.refused(*argv)
            self.assertIn('available: "Alpha", "Beta"', err)
        err = self.refused("slice", "done", "--goal", "Alpha", "--slice", "Two")
        self.assertIn("goal 'Alpha'", err)
        self.assertIn('available: "One"', err)
        err = self.refused("slice", "done", "--goal", "Beta", "--slice", "One")
        self.assertIn("available: (none)", err)

    def test_refusals(self):
        self.ok("goal", "create", "G")
        self.ok("slice", "create", "--goal", "G", "S")
        sid = records()["S"].id
        for argv, expected in (
            ((), "no command"),
            (("goal",), "unknown command: goal"),
            (("goal", "delete", "--goal", "G"), "unknown command: goal delete"),
            (("session", "delete"), "unknown command: session delete"),
            (("session", "rename", "x"), "pass --session ID"),
            (("goal", "done", "--session", "x"), "takes no --session"),
            (("goal", "create"), "goal needs a name"),
            (("goal", "create", "g"), "already exists"),
            (("goal", "done"), "goal done needs --goal"),
            (("slice", "create", "x"), "slice create needs --goal"),
            (("slice", "done", "--goal", "G"), "slice done needs --slice"),
            (("slice", "done", "--slice", "S"), "--goal G --slice S"),
            (("goal", "done", "--goal", sid), "is a slice"),
            (("goal", "done", "G"), "unexpected words"),
            (("goal", "done", "--goal"), "--goal needs a value"),
            (("goal", "done", "--goal", ""), "--goal needs a value"),
            (("goal", "done", "--goal", "--json"), "--goal needs a value"),
            (("goal", "done", "--goal", "G", "--goal", "G"), "given twice"),
            (("goal", "create", "x", "--jsno"), "unknown option: --jsno"),
            (("goal", "create", "x", "--all"), "takes no --all"),
            (("goal", "create", "--goal", "G", "x"), "takes no --goal"),
        ):
            self.assertIn(expected, self.refused(*argv), argv)

    def test_double_dash_keeps_an_option_like_name(self):
        self.ok("goal", "create", "--", "--all", "the", "things")
        self.assertIn("--all the things", records())

    def test_project_option_and_ids_across_projects(self):
        for project in (OTHER, HERE + "/sub"):
            panel.create_goal(project, "seed")
            panel.delete_goal(project, records(project)["seed"].id)
        self.ok("goal", "create", "--project", OTHER, "Far")
        self.assertEqual(list(records(OTHER)), ["Far"])
        self.assertEqual(records(), {})
        gid = records(OTHER)["Far"].id
        self.assertIn('available: (none)',
                      self.refused("goal", "done", "--goal", "Far"))
        self.ok("goal", "done", "--goal", "Far", "--project", OTHER + "/")
        # An id needs no project; an explicit project restricts it.
        self.ok("goal", "reopen", "--goal", gid)
        self.refused("goal", "done", "--goal", gid, "--project", HERE)
        self.ok("slice", "create", "--goal", gid, "Near")
        self.assertEqual(records(OTHER)["Near"].parent, gid)
        self.ok("goal", "create", "--project", "sub", "Rel")
        self.assertIn("Rel", records(HERE + "/sub"))

    def test_options_go_anywhere(self):
        self.ok("goal", "create", "G")
        gid = records()["G"].id
        self.ok("goal", "rename", "New", "--goal", "G")
        self.assertEqual(records()["New"].id, gid)
        self.assertIn(
            "unknown option: --gaol",
            self.refused("goal", "rename", "--gaol", "G2", "Other"),
        )

    def test_mistyped_project_is_refused(self):
        err = self.refused("goal", "create", "x", "--project", "/work/ap")
        self.assertEqual(err, "no such directory or known project: /work/ap")

    def test_project_symlink_gives_the_callers_key(self):
        real = Path(self.tmpdir.name).resolve() / "real"
        real.mkdir()
        link = real.with_name("link")
        link.symlink_to(real)
        line = self.ok("goal", "create", "G", "--project", str(link))
        self.assertIn(f"in project {real}", line)
        self.assertEqual(list(records(str(real))), ["G"])
        self.assertEqual(records(str(link)), {})

    def test_result_needs_no_read_after_the_write(self):
        write = panel.state.write_store_atomic

        def write_then_break(store, data):
            write(store, data)
            self.file.write_text("{")

        self.ok("goal", "create", "G")
        gid = records()["G"].id
        good = self.file.read_text()
        for argv in (("goal", "done", "--goal", "G"),
                     ("goal", "rename", "--goal", gid, "H"),
                     ("slice", "create", "--goal", gid, "S")):
            self.file.write_text(good)
            panel.state._goals_cache = None
            with mock.patch.object(
                panel.state, "write_store_atomic", write_then_break
            ):
                self.assertIn(gid, self.ok(*argv))

    def test_undecodable_name_is_refused_before_writing(self):
        err = self.refused("goal", "create", "bad\udcff")
        self.assertEqual(err, "goal name is not valid UTF-8")

    def test_output_failure_is_not_a_read_failure(self):
        class Broken(io.StringIO):
            def write(self, text):
                raise BrokenPipeError(32, "Broken pipe")

        err = io.StringIO()
        with contextlib.redirect_stdout(Broken()), \
                contextlib.redirect_stderr(err):
            code = panel.cli.run(["goal", "create", "G"], HERE)
        self.assertEqual(
            (code, err.getvalue()), (1, "could not write output: Broken pipe\n")
        )
        self.assertIn("G", records())

    def test_corrupt_store_is_refused(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("{")
        for argv in (("goal", "create", "x"), ("goal", "done", "--goal", "x"),
                     ("list",)):
            self.assertEqual(self.refused(*argv), panel.GOALS_UNREADABLE)


class ListTests(CliCase):
    def setUp(self):
        super().setUp()
        self.goal = panel.create_goal(HERE, "Goal")
        self.slice = panel.create_slice(HERE, self.goal.id, "Slice")
        panel.move_session(HERE, "in-goal", self.goal.id)
        panel.move_session(HERE, "in-slice", self.slice.id)
        panel.create_goal("/work/empty", "Quiet")

        def load_groups():
            return [
                panel.Group(HERE, [
                    session("loose", HERE, 3.0),
                    session("in-goal", HERE, 2.0),
                    session("in-slice", HERE, 1.0),
                ]),
                panel.Group(OTHER, [session("far", OTHER, 1.0)]),
            ]

        patcher = mock.patch.object(panel.status, "load_groups", load_groups)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tree_of_the_callers_project(self):
        lines = self.ok("list").splitlines()
        self.assertEqual(lines[0], HERE)
        self.assertEqual(
            [line.split()[-1] for line in lines[1:]],
            [self.goal.id, self.slice.id, "in-slice", "in-goal", "loose"],
        )
        self.assertEqual(
            [len(line) - len(line.lstrip()) for line in lines[1:]],
            [2, 4, 6, 4, 2],
        )

    def test_all_covers_every_project(self):
        text = self.ok("list", "--all")
        for expected in (HERE, OTHER, "/work/empty", "Quiet", "far"):
            self.assertIn(expected, text)

    def test_project_and_empty_project(self):
        self.assertIn("far", self.ok("list", "--project", OTHER))
        self.assertNotIn("loose", self.ok("list", "--project", OTHER))
        self.assertEqual(
            self.ok("list", cwd="/nowhere"), "/nowhere\n  (nothing here)"
        )

    def test_json(self):
        data = json.loads(self.ok("list", "--json"))
        self.assertEqual((data["ok"], data["changed"]), (True, False))
        [project] = data["projects"]
        self.assertEqual(project["project"], HERE)
        [goal] = project["goals"]
        self.assertEqual(goal["id"], self.goal.id)
        self.assertEqual([s["id"] for s in goal["sessions"]], ["in-goal"])
        [child] = goal["slices"]
        self.assertEqual(child["id"], self.slice.id)
        self.assertNotIn("slices", child)
        self.assertEqual([s["id"] for s in child["sessions"]], ["in-slice"])
        self.assertEqual(
            set(project["sessions"][0]),
            {"id", "title", "status", "harness", "last_active"},
        )

    def test_refusals(self):
        self.refused("list", "x")
        self.refused("list", "--goal", "Goal")
        self.refused("list", "--all", "--project", HERE)
        self.refused("list", cwd="")


class PromptTests(GoalStoreCase):
    def setUp(self):
        super().setUp()
        self.goal = panel.create_goal("/p", "Goal")
        self.slice = panel.create_slice("/p", self.goal.id, "Slice one")
        self.group = panel.Group("/p", [session("a", "/p", 1.0)])
        panel.attach_goals([self.group])
        self.goal_row = ("goal", self.group, self.goal)
        self.slice_row = ("slice", self.group, self.slice)

    def command(self, line: str, row, collapsed=None):
        return panel.apply_command(
            line, row, [self.group], set() if collapsed is None else collapsed
        )

    def test_highlighted_row(self):
        for row, noun, node in (
            (self.goal_row, "goal", self.goal),
            (self.slice_row, "slice", self.slice),
        ):
            key = (noun, node.id, "/p")
            collapsed = {"/p"}
            self.assertEqual(
                self.command(f"{noun} done", row, collapsed),
                (f" done: '{node.name}' ", key),
            )
            self.assertEqual(collapsed, set())
            self.assertTrue(records("/p")[node.name].done)
            self.assertEqual(
                self.command(f"{noun} done", row),
                (f" no change: '{node.name}' is already done ", key),
            )
            self.assertEqual(
                self.command(f"{noun} reopen", row),
                (f" reopened: '{node.name}' ", key),
            )
            self.assertFalse(records("/p")[node.name].done)

    def test_named_target_wins_over_the_highlight(self):
        other = panel.create_goal("/p", "Other one")
        message, key = self.command('goal done --goal "other ONE"', self.goal_row)
        self.assertEqual(key, ("goal", other.id, "/p"))
        self.assertTrue(records("/p")["Other one"].done)
        self.assertFalse(records("/p")["Goal"].done)
        row = ("session", self.group, self.group.sessions[0])
        message, key = self.command(
            "slice done --goal Goal --slice 'Slice one'", row
        )
        self.assertEqual(key, ("slice", self.slice.id, "/p"))
        message, key = self.command(
            f"slice reopen --slice {self.slice.id}", None
        )
        self.assertEqual(key, ("slice", self.slice.id, "/p"))

    def test_wrong_kind_row_is_refused(self):
        session_row = ("session", self.group, self.group.sessions[0])
        before = self.file.read_text()
        for line, row in (
            ("goal done", self.slice_row),
            ("goal reopen", session_row),
            ("slice done", self.goal_row),
            ("slice reopen", None),
            ("goal done --project /q", self.goal_row),
        ):
            message, key = self.command(line, row)
            self.assertTrue(message.startswith(f" highlight a {line.split()[0]}"),
                            message)
            self.assertIsNone(key)
        self.assertEqual(self.file.read_text(), before)

    def test_options_go_anywhere(self):
        text, node = run_command("goal rename New --goal Goal", "/p")
        self.assertEqual((node.id, node.name), (self.goal.id, "New"))
        before = self.file.read_text()
        for line, expected in (
            ("goal rename --gaol G2 Other", "unknown option: --gaol"),
            ("goal create Fix the --jsno flag", "unknown option: --jsno"),
            ("goal create x --json", "--json works only from the shell"),
            ("goal create x --all", "--all works only from the shell"),
        ):
            text, node = run_command(line, "/p", self.goal)
            self.assertEqual((text, node), (expected, None), line)
        self.assertEqual(self.file.read_text(), before)
        _, node = run_command("goal create Bob's \"big\" day", "/p")
        self.assertEqual(node.name, "Bob's \"big\" day")
        _, node = run_command('slice create Tokens --goal="New"', "/p")
        self.assertEqual((node.name, node.parent), ("Tokens", self.goal.id))
        _, node = run_command("goal create -- --goal  posts", "/p")
        self.assertEqual(node.name, "--goal posts")
        _, node = run_command("slice create --goal New API: v2", "/p")
        self.assertEqual((node.name, node.parent), ("API: v2", self.goal.id))
        text, node = run_command('goal done --goal "Goal', "/p")
        self.assertEqual(text, "--goal has an unmatched quote")
        text, node = run_command("goal done Goal", "/p")
        self.assertIn("unexpected words", text)


# The command line with a pause after every store read, so that without the
# write lock the parallel processes reliably overwrite each other.
SLOW_CLI = """
import sys, time
from panel import cli, state

read = state.read_store

def slow_read(store):
    data = read(store)
    time.sleep(0.1)
    return data

state.read_store = slow_read
raise SystemExit(cli.run(sys.argv[2:], sys.argv[1]))
"""


class ProcessTests(CliCase):
    def env(self, **extra) -> dict:
        env = dict(os.environ, SASSY_CODE_STATE_DIR=panel.state.STATE_DIR)
        env.pop("TMUX", None)
        env.update(extra)
        return env

    def test_parallel_creates_all_survive(self):
        names = [f"goal-{n}" for n in range(8)]
        running = [
            subprocess.Popen(
                [sys.executable, "-c", SLOW_CLI, HERE,
                 "goal", "create", name],
                cwd=ROOT, env=self.env(),
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            )
            for name in names
        ]
        for process in running:
            _, err = process.communicate(timeout=60)
            self.assertEqual((process.returncode, err), (0, ""))
        self.assertEqual(sorted(records()), sorted(names))

    def test_non_utf8_output_encoding(self):
        for argv in (("goal", "create", "caf\u00e9"), ("list",)):
            result = subprocess.run(
                [str(ROOT / "main"), *argv], cwd=self.tmpdir.name,
                env=self.env(
                    PYTHONIOENCODING="ascii:strict", HOME=self.tmpdir.name
                ),
                capture_output=True, timeout=60,
            )
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            self.assertIn("caf\u00e9".encode(), result.stdout)


class LauncherTests(CliCase):
    def test_main_runs_the_cli_in_the_callers_directory(self):
        caller = Path(self.tmpdir.name).resolve() / "my project"
        # A `panel` package in the caller's directory must not be imported.
        (caller / "panel").mkdir(parents=True)
        (caller / "panel" / "__init__.py").write_text("raise SystemExit(9)\n")
        env = dict(os.environ, SASSY_CODE_STATE_DIR=panel.state.STATE_DIR)
        env.pop("TMUX", None)
        result = subprocess.run(
            [str(ROOT / "main"), "goal", "create", "From", "a shell"],
            cwd=caller, env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(list(records(str(caller))), ["From a shell"])
        result = subprocess.run(
            [str(ROOT / "main"), "goal", "done", "--goal", "nope"],
            cwd=caller, env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual((result.returncode, result.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
