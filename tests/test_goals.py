#!/usr/bin/env python3
"""Goal store, command line, row model, filter and --list tests."""
from __future__ import annotations

import curses
import errno
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.goal_case import GoalStoreCase, panel, run_command, session

class StoreTests(GoalStoreCase):
    def test_missing_file_means_no_goals(self):
        self.assertEqual(panel.goals.load_goals(), ({}, False))

    def test_create_round_trip(self):
        before = time.time()
        goal = panel.create_goal("/p", "  Auth   rework ")
        data = json.loads(self.file.read_text())
        self.assertEqual(data["version"], 1)
        rec = data["projects"]["/p"][0]
        self.assertEqual(rec["name"], "Auth rework")
        self.assertEqual(rec["id"], goal.id)
        self.assertEqual(len(rec["id"]), 36)
        self.assertGreaterEqual(rec["created"], before)
        self.assertEqual(
            (rec["done"], rec["collapsed"], rec["sessions"]), (False, False, [])
        )
        goals, bad = panel.load_goals()
        self.assertFalse(bad)
        self.assertEqual(goals["/p"][0].name, "Auth rework")

    def test_write_is_atomic_and_leaves_no_temp_files(self):
        with mock.patch.object(os, "replace", side_effect=OSError("x")):
            with self.assertRaises(OSError):
                panel.create_goal("/p", "a")
        self.assertFalse(self.file.exists())
        self.assertEqual(
            [p.name for p in Path(panel.state.STATE_DIR).iterdir()], [".lock"]
        )
        with mock.patch.object(os, "replace", wraps=os.replace) as r:
            panel.create_goal("/p", "a")
        self.assertEqual(Path(r.call_args[0][1]), self.file)

    def test_mutation_rereads_the_file(self):
        panel.create_goal("/p", "one")
        data = json.loads(self.file.read_text())
        data["projects"]["/p"].append(
            {"id": "other", "name": "theirs", "created": 1, "done": False,
             "collapsed": False, "sessions": []}
        )
        self.file.write_text(json.dumps(data))
        panel.create_goal("/p", "two")  # another panel wrote in between
        names = [g["name"] for g in json.loads(self.file.read_text())["projects"]["/p"]]
        self.assertEqual(names, ["one", "theirs", "two"])

    def test_reloads_when_mtime_changes(self):
        panel.create_goal("/p", "one")
        self.assertEqual(len(panel.load_goals()[0]["/p"]), 1)
        data = json.loads(self.file.read_text())
        data["projects"]["/p"][0]["collapsed"] = True
        self.file.write_text(json.dumps(data, indent=4))
        self.assertTrue(panel.load_goals()[0]["/p"][0].collapsed)

    def test_corrupt_file_is_never_overwritten(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("{")
        goals, bad = panel.load_goals()
        self.assertEqual((goals, bad), ({}, True))
        with self.assertRaises(panel.GoalError):
            panel.create_goal("/p", "x")
        self.assertEqual(self.file.read_text(), "{")
        text, goal = run_command("goal create x", "/p")
        self.assertEqual(text, panel.GOALS_UNREADABLE)
        self.assertIsNone(goal)
        self.assertEqual(self.file.read_text(), "{")

    def test_wrong_shape_counts_as_corrupt(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text('{"version": 2, "projects": {}}')
        self.assertTrue(panel.load_goals()[1])

    def test_set_collapsed_persists(self):
        goal = panel.create_goal("/p", "a")
        panel.set_goal_collapsed("/p", goal.id, True)
        self.assertTrue(panel.load_goals()[0]["/p"][0].collapsed)


class CommandTests(GoalStoreCase):
    def test_mutators_on_missing_project_raise_goal_error(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"version": 1, "projects": {}}))
        with self.assertRaises(panel.GoalError):
            panel.delete_goal("/p", "gone")
        with self.assertRaises(panel.GoalError):
            panel.rename_goal("/p", "gone", "x")
        with self.assertRaises(panel.GoalError):
            panel.toggle_goal_done("/p", "gone")
        goal = panel.Goal(id="gone", name="g", created=0.0)
        group = panel.Group(cwd="/p")
        text, key = panel.delete_goal_row([group], ("goal", group, goal))
        self.assertIn("no longer exists", text)
        self.assertIsNone(key)

    def test_create_keeps_colons_in_the_name(self):
        text, goal = run_command("goal create API: v2 rewrite", "/p")
        self.assertEqual(goal.name, "API: v2 rewrite")
        self.assertIn("created", text)

    def test_empty_name(self):
        for line in ("goal create", "goal create   "):
            text, goal = run_command(line, "/p")
            self.assertEqual(text, "goal needs a name")
            self.assertIsNone(goal)
        self.assertFalse(self.file.exists())

    def test_duplicate_in_project_is_refused_case_insensitively(self):
        run_command("goal create Auth rework", "/p")
        text, goal = run_command("goal create auth REWORK", "/p")
        self.assertIn("already exists", text)
        self.assertIsNone(goal)
        self.assertEqual(len(panel.load_goals()[0]["/p"]), 1)
        text, goal = run_command("goal create auth rework", "/q")
        self.assertIsNotNone(goal)

    def test_unknown_command(self):
        text, goal = run_command("nonsense stuff", "/p")
        self.assertEqual(text, "unknown command: nonsense")
        self.assertIsNone(goal)

    def test_known_noun_with_missing_or_wrong_verb_is_unknown(self):
        for line, typed in (
            ("goal", "goal"),
            ("goal foo bar", "goal foo"),
            ("session", "session"),
        ):
            text, node = run_command(line, "/p")
            self.assertEqual(text, f"unknown command: {typed}")
            self.assertIsNone(node)
        self.assertFalse(self.file.exists())

    def test_old_colon_spellings_are_unknown_and_change_nothing(self):
        goal = panel.create_goal("/p", "Goal")
        before = self.file.read_text()
        for old in ("goal:create", "goal:rename", "slice:create",
                    "slice:rename", "session:rename"):
            text, node = run_command(f"{old} x", "/p", goal)
            self.assertEqual(text, f"unknown command: {old}")
            self.assertIsNone(node)
        self.assertEqual(self.file.read_text(), before)

    def test_slice_create_command_targets_the_highlighted_goal(self):
        goal = panel.create_goal("/p", "Goal")
        text, node = run_command("slice create Phase two", "/p", goal)
        self.assertIn("created slice", text)
        self.assertEqual(node.parent, goal.id)
        panel.state._goals_cache = None
        self.assertEqual(len(panel.load_goals()[0]["/p"]), 2)
        # On a slice, the new slice is a sibling under the same parent.
        text, sibling = run_command(
            "slice create Phase three", "/p", node, "slice"
        )
        self.assertEqual(sibling.parent, goal.id)
        text, refused = run_command("slice create x", "/p", None)
        self.assertIn("highlight a goal", text)
        self.assertIsNone(refused)

    def test_no_project(self):
        text, goal = run_command("goal create x", None)
        self.assertTrue(text)
        self.assertIsNone(goal)

    def test_edit_keys(self):
        t = ""
        for ch in "ab":
            t, _ = panel.apply_edit_key(t, ch)
        self.assertEqual(t, "ab")
        self.assertEqual(panel.apply_edit_key(t, 127), ("a", None))
        self.assertEqual(panel.apply_edit_key(t, "\n"), ("ab", "submit"))
        self.assertEqual(panel.apply_edit_key(t, 27), ("ab", "cancel"))


class WiringTests(GoalStoreCase):
    def groups(self):
        groups = [panel.Group("/p", [session("a", "/p", 100.0)])]
        panel.attach_goals(groups)
        return groups

    def test_highlighted_row_is_bounds_checked(self):
        rows = [("group", None, None)]
        self.assertEqual(panel.highlighted_row(rows, 0), rows[0])
        self.assertIsNone(panel.highlighted_row(rows, 1))
        self.assertIsNone(panel.highlighted_row(rows, -1))
        self.assertIsNone(panel.highlighted_row([], 0))

    def test_command_creates_goal_in_highlighted_project(self):
        groups = self.groups()
        row = ("session", groups[0], groups[0].sessions[0])
        collapsed = {"/p", "/other"}
        message, key = panel.apply_command(
            "goal create ship it", row, groups, collapsed
        )
        self.assertIn("created goal 'ship it'", message)
        self.assertEqual(collapsed, {"/other"})
        self.assertEqual(key[0], "goal")
        self.assertEqual(key[2], "/p")
        self.assertEqual(groups[0].goals[0].id, key[1])  # goals reloaded

    def test_command_without_a_project_selects_nothing(self):
        collapsed = {"/p"}
        message, key = panel.apply_command("goal create x", None, [], collapsed)
        self.assertTrue(message)
        self.assertIsNone(key)
        self.assertEqual(collapsed, {"/p"})

    def test_failed_command_keeps_state(self):
        groups = self.groups()
        row = ("group", groups[0], None)
        message, key = panel.apply_command("nope", row, groups, {"/p"})
        self.assertIn("unknown command", message)
        self.assertIsNone(key)

    def test_toggle_goal_persists_collapse(self):
        groups = self.groups()
        gl = panel.create_goal("/p", "a")
        panel.attach_goals(groups)
        for value in (True, False, True):
            self.assertEqual(panel.toggle_goal(groups, groups[0], gl, value), "")
            self.assertEqual(panel.load_goals()[0]["/p"][0].collapsed, value)
            self.assertEqual(groups[0].goals[0].collapsed, value)

    def test_toggle_goal_reports_a_vanished_goal(self):
        groups = self.groups()
        gl = panel.create_goal("/p", "a")
        self.file.write_text('{"version": 1, "projects": {"/p": []}}')
        error = panel.toggle_goal(groups, groups[0], gl, True)
        self.assertIn("no longer exists", error)


class PromptTests(unittest.TestCase):
    def test_zwj_is_accepted(self):
        t = ""
        for ch in "\U0001F468\u200d\U0001F469":
            t, _ = panel.apply_edit_key(t, ch)
        self.assertEqual(t, "\U0001F468\u200d\U0001F469")

    def test_tail_trims_by_display_width(self):
        self.assertEqual(panel.tail_by_width("abcdef", 3), "def")
        self.assertEqual(panel.tail_by_width("漢字漢字", 5), "漢字")
        self.assertEqual(panel.tail_by_width("ab", 10), "ab")

    def test_prompt_survives_resize_and_draw_errors(self):
        scr = mock.Mock()
        scr.getmaxyx.return_value = (5, 20)
        scr.addnstr.side_effect = curses.error
        scr.get_wch.side_effect = [curses.KEY_RESIZE, "x", "\n"]
        with mock.patch.object(curses, "curs_set"):
            self.assertEqual(panel.prompt_line(scr, "f: "), "x")
        self.assertGreaterEqual(scr.getmaxyx.call_count, 3)


def goal(gid: str, name: str, created: float, sessions=(), collapsed=False):
    return panel.Goal(gid, name, created, False, collapsed, list(sessions))


class RowTests(unittest.TestCase):
    def group(self):
        a = session("a", "/p", 100.0)
        b = session("b", "/p", 300.0)
        c = session("c", "/p", 200.0)
        for s in (a, b, c):
            s.status = "needs_input"
        g = panel.Group("/p", [b, c, a])
        g.goals = [goal("g1", "Auth rework", 50.0, ["a", "c"]),
                   goal("g2", "Empty one", 250.0)]
        return g

    def kinds(self, g, flt="", **kw):
        return [
            (k, getattr(x, "id", None) if k != "more" else None)
            for k, _, x in panel.rows_for([g], flt, **kw)
        ]

    def test_interleave_by_recency(self):
        # b(300) loose, g2 created 250, g1 ranks by c(200); a is inside g1.
        self.assertEqual(
            self.kinds(self.group()),
            [("group", None), ("session", "b"), ("goal", "g2"),
             ("goal", "g1"), ("session", "c"), ("session", "a")],
        )

    def test_collapsed_goal_hides_its_sessions(self):
        g = self.group()
        g.goals[0].collapsed = True
        ids = [i for _, i in self.kinds(g)]
        self.assertNotIn("a", ids)
        self.assertIn("g1", ids)

    def test_row_key_follows_goal(self):
        g = self.group()
        rows = list(panel.rows_for([g], ""))
        key = panel.row_key(rows[3])
        self.assertEqual(key, ("goal", "g1", "/p"))
        g.goals[0].sessions = []
        g.goals[0].created = 999.0
        after = list(panel.rows_for([g], ""))
        self.assertEqual(panel.row_key(after[panel.cursor_for_key(after, key)]), key)
        self.assertEqual(panel.cursor_for_key(after, ("goal", "gone", "/p")), 0)

    def test_empty_goal_hint_is_stable_unselectable_and_mentions_n(self):
        g = self.group()
        items = list(panel.rows_for([g], ""))
        lines, starts, heights = panel.build_lines(items, 60, set(), "")
        hints = [(t, k, i) for t, k, i in lines if k == "hint"]
        self.assertEqual(len(hints), 1)
        text, _, idx = hints[0]
        self.assertEqual(idx, -1)  # never a cursor stop
        self.assertEqual(text.strip(), panel.goal_hint(g, g.goals[1]))
        goal_idx = [i for i, it in enumerate(items) if it[0] == "goal"][0]
        for h in panel.GOAL_HINTS:
            self.assertRegex(h, r"\bn\b")
        self.assertEqual(sum(1 for it in items if it[0] == "goal"), 2)
        self.assertGreaterEqual(heights[goal_idx], 1)

    def test_goal_line_layout(self):
        g = self.group()
        items = list(panel.rows_for([g], ""))
        lines, _, _ = panel.build_lines(items, 30, set(), "")
        goal_lines = [t for t, k, _ in lines if k == "goal"]
        self.assertTrue(goal_lines[0].startswith("  ▾ Empty one  (0)"))
        self.assertTrue(goal_lines[1].startswith("  ▾ Auth rework  (2)"))
        for t in goal_lines:
            self.assertLessEqual(panel.display_width(t), 29)
        nested = [t for t, k, _ in lines if k == "session"]
        self.assertTrue(nested[1].startswith("    "))  # inside the goal
        self.assertRegex(nested[0], r"^  \S")  # loose, level with the goals

    def test_goal_and_loose_session_share_mark_and_name_columns(self):
        g = self.group()
        lines, _, _ = panel.build_lines(list(panel.rows_for([g], "")), 40, set(), "")
        loose = next(t for t, k, _ in lines if k == "session")
        goal_line = next(t for t, k, _ in lines if k == "goal")
        self.assertEqual(goal_line.index("▾"), 2)
        self.assertRegex(loose, r"^  \S \S")
        self.assertEqual(goal_line.index("Empty"), 4)

    def test_empty_goal_hints_are_distinct_stable_and_age_ordered(self):
        g = panel.Group("/p", [])
        g.goals = [goal(f"id-{i}", f"G{i}", 10.0 + i) for i in range(len(panel.GOAL_HINTS))]
        hints = [panel.goal_hint(g, x) for x in g.goals]
        self.assertEqual(len(set(hints)), len(panel.GOAL_HINTS))
        self.assertEqual(hints, [panel.goal_hint(g, x) for x in g.goals])
        # a newer goal never changes an older goal's line
        older = hints[:3]
        g.goals.append(goal("newest", "N", 999.0))
        self.assertEqual(older, [panel.goal_hint(g, x) for x in g.goals[:3]])
        # more empty goals than lines wraps instead of failing
        self.assertIn(panel.goal_hint(g, g.goals[-1]), panel.GOAL_HINTS)
        self.assertGreaterEqual(len(panel.GOAL_HINTS), 12)

    def test_goal_holding_only_slices_gets_no_hint(self):
        g = panel.Group("/p", [])
        parent = goal("g1", "Parent", 10.0)
        child = goal("s1", "Slice", 20.0)
        child.parent = parent.id
        g.goals = [parent, child]
        items = list(panel.rows_for([g], ""))
        lines, _, _ = panel.build_lines(items, 60, set(), "")
        hints = [(t.strip(), i) for i, (t, k, _) in enumerate(lines)
                 if k == "hint"]
        self.assertEqual(hints, [(panel.goal_hint(g, child), 3)])
        self.assertEqual(lines[2][1], "slice")

    def test_empty_slice_gets_a_hint(self):
        g = panel.Group("/p", [])
        parent = goal("g1", "Parent", 10.0)
        child = goal("s1", "Slice", 20.0)
        child.parent = parent.id
        g.goals = [parent, child]
        lines, _, _ = panel.build_lines(
            list(panel.rows_for([g], "")), 60, set(), ""
        )
        hints = [t for t, k, _ in lines if k == "hint"]
        self.assertEqual([t.strip() for t in hints],
                         [panel.goal_hint(g, child)])
        slice_text = next(t for t, k, _ in lines if k == "slice")
        # It stands where the slice's first session would put its mark.
        self.assertEqual(hints[0].index(panel.goal_hint(g, child)),
                         slice_text.index("Slice"))

    def test_max_length_hint_fits_panel_width_at_every_depth(self):
        w = 20
        longest = max(panel.GOAL_HINTS, key=panel.display_width)
        self.assertGreater(panel.display_width(longest), w)
        expected = {}
        for depth in (0, 1, 2):
            expected[depth] = panel.truncate_cols(
                " " * panel.core.INDENT * (depth + 1) + longest, w - 1
            )
            self.assertLessEqual(panel.display_width(expected[depth]), w - 1)
            self.assertTrue(expected[depth].endswith("…"))

        # A goal hint at depth 1 and a slice hint at depth 2 use the longest
        # GOAL_HINTS line (ids chosen so crc32 picks index 11).
        for gid, depth in (("g0", 1), ("s30", 2)):
            g = panel.Group("/p", [])
            if depth == 1:
                g.goals = [goal(gid, "Empty", 10.0)]
            else:
                parent = goal("parent", "Parent", 10.0)
                child = goal(gid, "Slice", 20.0)
                child.parent = parent.id
                g.goals = [parent, child]
            lines, _, _ = panel.build_lines(
                list(panel.rows_for([g], "")), w, set(), ""
            )
            text = next(t for t, k, _ in lines if k == "hint")
            self.assertEqual(text, expected[depth])
            self.assertLessEqual(panel.display_width(text), w - 1)

    def test_hint_lines_are_unique_per_project_and_stable(self):
        g = panel.Group("/p", [])
        parent = goal("g1", "Parent", 10.0)
        first = goal("s1", "First", 20.0)
        first.parent = parent.id
        second = goal("s2", "Second", 30.0)
        second.parent = parent.id
        g.goals = [parent, first, second, goal("g2", "Empty", 40.0)]

        def hints():
            lines, _, _ = panel.build_lines(
                list(panel.rows_for([g], "")), 60, set(), ""
            )
            return [t.strip() for t, k, _ in lines if k == "hint"]

        first_refresh = hints()
        self.assertEqual(len(first_refresh), 3)
        self.assertEqual(len(set(first_refresh)), 3)
        self.assertEqual(hints(), first_refresh)

    def test_collapsed_goal_shows_arrow_and_no_hint(self):
        g = self.group()
        g.goals[1].collapsed = True
        lines, _, _ = panel.build_lines(list(panel.rows_for([g], "")), 40, set(), "")
        self.assertIn("▸ Empty one", [t for t, k, _ in lines if k == "goal"][0])
        self.assertFalse([1 for _, k, _ in lines if k == "hint"])

    def test_filter_matches_goal_name_and_expands(self):
        g = self.group()
        g.goals[0].collapsed = True
        got = self.kinds(g, "auth")
        self.assertEqual(
            got,
            [("group", None), ("goal", "g1"), ("session", "c"), ("session", "a")],
        )

    def test_filter_on_session_shows_only_its_goal_match(self):
        g = self.group()
        g.sessions[2].name = "zed task"  # session a
        got = self.kinds(g, "zed")
        self.assertIn(("goal", "g1"), got)
        self.assertIn(("session", "a"), got)
        self.assertNotIn(("session", "c"), got)
        self.assertNotIn(("goal", "g2"), got)

    def test_filter_without_matches_hides_project(self):
        self.assertEqual(self.kinds(self.group(), "zzz"), [])

    def test_goal_sessions_without_files_are_hidden(self):
        g = self.group()
        g.goals[1].sessions = ["missing"]
        self.assertEqual(len(panel.goal_members(g, g.goals[1])), 0)

    def test_list_lines_nest_goals(self):
        g = self.group()
        g.goals[0].done = True
        out = panel.main.list_lines([g])
        joined = "\n".join(out)
        self.assertRegex(joined, r"(?m)^  ▾ Empty one  \(0\)$")
        self.assertRegex(joined, r"(?m)^  ✓ Auth rework  \(2\)$")
        self.assertRegex(joined, r"(?m)^    .*  c$")
        self.assertRegex(joined, r"(?m)^  \S.*  b$")


class NewInGoalTests(GoalStoreCase):
    def setUp(self):
        super().setUp()
        self.pi = session("p1", "/p", 100.0)
        self.cl = session("c1", "/p", 300.0)
        self.cl.harness = "claude"
        self.loose = session("l1", "/p", 200.0)
        self.group = panel.Group("/p", [self.cl, self.loose, self.pi])
        self.goal = panel.create_goal("/p", "g")
        panel.goals.mutate_goals(
            lambda d: d["projects"]["/p"][0]["sessions"].extend(["p1"])
        )
        panel.attach_goals([self.group])

    def test_plan_for_each_row_kind(self):
        g = self.group
        gid = self.goal.id
        table = (
            (("session", g, self.pi), ("pi", gid)),
            (("session", g, self.loose), ("pi", None)),
            (("group", g, None), ("claude", None)),
            # Goal row: its newest member's harness beats the project's.
            (("goal", g, g.goals[0]), ("pi", gid)),
        )
        for row, expected in table:
            with self.subTest(kind=row[0]):
                self.assertEqual(panel.new_session_plan(row), expected)

    def test_empty_goal_falls_back_to_project_newest(self):
        empty = panel.create_goal("/p", "empty")
        panel.attach_goals([self.group])
        gl = next(x for x in self.group.goals if x.id == empty.id)
        self.assertEqual(
            panel.new_session_plan(("goal", self.group, gl)),
            ("claude", empty.id),
        )

    def run_new(self, harness, goal_id, order):
        def spawn(cwd, sid, h):
            stored = panel.load_goals()[0]["/p"][0].sessions
            order.append((sid in stored, h))
            return "%9"

        with mock.patch.object(
            panel.panes, "visible_layout", return_value=("%1", [object()], "%2")
        ), mock.patch.object(
            panel.panes, "spawn_new_session_pane", side_effect=spawn
        ), mock.patch.object(
            panel.actions, "_present_pane", return_value=None
        ), mock.patch.object(panel.state, "_write_state"):
            return panel.new_session(
                "%1", "/p", [self.group], {}, harness, goal_id
            )

    def test_id_is_filed_before_spawn_for_both_harnesses(self):
        for harness in ("pi", "claude"):
            order = []
            self.assertIsNone(self.run_new(harness, self.goal.id, order))
            self.assertEqual(order, [(True, harness)])

    def test_loose_start_leaves_goals_alone(self):
        before = self.file.read_text()
        self.assertIsNone(self.run_new("pi", None, []))
        self.assertEqual(self.file.read_text(), before)

    def test_starting_in_a_done_goal_reopens_it(self):
        def done(d):
            rec = d["projects"]["/p"][0]
            rec["done"], rec["collapsed"] = True, True

        panel.mutate_goals(done)
        self.assertIsNone(self.run_new("pi", self.goal.id, []))
        gl = panel.load_goals()[0]["/p"][0]
        self.assertEqual((gl.done, gl.collapsed), (False, False))

    def test_unreadable_store_still_spawns_with_warning(self):
        self.file.write_text("{ nope")
        panel.state._goals_cache = None
        spawned = []
        with mock.patch.object(
            panel.panes, "visible_layout", return_value=("%1", [object()], "%2")
        ), mock.patch.object(
            panel.panes, "spawn_new_session_pane",
            side_effect=lambda *a: spawned.append(a) or "%9",
        ), mock.patch.object(
            panel.actions, "_present_pane", return_value=None
        ), mock.patch.object(panel.state, "_write_state"):
            warning = panel.new_session(
                "%1", "/p", [self.group], {}, "pi", self.goal.id
            )
        self.assertEqual(len(spawned), 1)
        self.assertIn("started outside the goal", warning)
        self.assertEqual(self.file.read_text(), "{ nope")  # never overwritten

    def test_vanished_goal_spawns_loose_with_warning(self):
        before = self.file.read_text()
        order = []
        warning = self.run_new("pi", "gone", order)
        self.assertEqual(
            warning, "goal no longer exists; started outside the goal"
        )
        self.assertEqual(order, [(False, "pi")])
        self.assertEqual(self.file.read_text(), before)

    def test_unwritable_store_spawns_loose_with_warning(self):
        order = []
        with mock.patch.object(
            panel.goals, "file_session_in_goal",
            side_effect=OSError(errno.ENOSPC, "No space left on device"),
        ):
            warning = self.run_new("pi", self.goal.id, order)
        self.assertEqual(
            warning,
            "could not save goal: No space left on device; "
            "started outside the goal",
        )
        self.assertEqual(order, [(False, "pi")])

    def test_goal_record_without_sessions_key_is_filed(self):
        def strip(d):
            del d["projects"]["/p"][0]["sessions"]

        panel.mutate_goals(strip)
        self.assertIsNone(self.run_new("pi", self.goal.id, []))
        stored = json.loads(self.file.read_text())["projects"]["/p"][0]
        self.assertEqual(len(stored["sessions"]), 1)


class NestingTests(unittest.TestCase):
    def group(self):
        a, b, c = (session(i, "/p", t) for i, t in
                   (("a", 100.0), ("b", 300.0), ("c", 200.0)))
        g = panel.Group("/p", [b, c, a])
        g.goals = [goal("g1", "G", 50.0, ["a", "b", "c", "ghost"])]
        return g

    def test_members_nest_newest_first_and_ghosts_hidden(self):
        rows = list(panel.rows_for([self.group()], "", expanded={"g1": 1}))
        self.assertEqual(
            [(k, getattr(x, "id", None)) for k, _, x in rows],
            [("group", None), ("goal", "g1"), ("session", "b"),
             ("session", "c"), ("session", "a"), ("goal_more", None)],
        )

    def test_goal_line_shows_count_and_newest_age(self):
        g = self.group()
        lines, _, _ = panel.build_lines(
            list(panel.rows_for([g], "")), 40, set(), ""
        )
        goal_line = next(t for t, k, _ in lines if k == "goal")
        self.assertIn("(3)", goal_line)
        self.assertTrue(goal_line.rstrip().endswith(panel.rel_time(300.0)))

    def test_cursor_falls_back_to_the_collapsed_goal(self):
        g = self.group()
        key = ("session", "c", "/p")
        g.goals[0].collapsed = True
        rows = list(panel.rows_for([g], ""))
        self.assertEqual(rows[panel.cursor_for_key(rows, key)][0], "goal")

    def test_footer_by_row_kind(self):
        # The D14 literals live in tests/test_keys.py; here only the goal-more
        # rewrite and the footer join/wrap are covered.
        g = self.group()
        goal = g.goals[0]
        self.assertEqual(
            panel.footer_items(("goal_more", g, (goal, 0, True))),
            ("⏎ less",),
        )
        goal_items = panel.footer_items(("goal", g, goal))
        line = panel.footer_lines(goal_items, 80)[0]
        self.assertEqual(line, "  ".join(goal_items))


class InheritanceTests(GoalStoreCase):
    """D17: Pi successors join their parent's goal at load time."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.tmpdir.name)
        self.pi = self.root / "pi"
        (self.pi / "project").mkdir(parents=True)
        for name, value in (
            ("PI_SESSIONS_DIR", str(self.pi)),
            ("CLAUDE_SESSIONS_DIR", str(self.root / "no-claude")),
        ):
            patcher = mock.patch.object(panel.core, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(panel.procs, "process_table", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cwd = "/work/proj"
        self.n = 0

    def write(self, sid, parent=None):
        self.n += 1
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z",
                           time.gmtime(time.time() - 1000 + self.n))
        header = {"type": "session", "id": sid, "cwd": self.cwd,
                  "timestamp": ts}
        if parent:
            header["parentSession"] = str(self.pi / "project" / f"{parent}.jsonl")
        lines = [header,
                 {"type": "message", "timestamp": ts,
                  "message": {"role": "user",
                              "content": [{"type": "text", "text": sid}]}},
                 {"type": "message", "timestamp": ts,
                  "message": {"role": "assistant",
                              "content": [{"type": "text", "text": "ok"}],
                              "stopReason": "stop"}}]
        (self.pi / "project" / f"{sid}.jsonl").write_text(
            "".join(json.dumps(o) + "\n" for o in lines))

    def file_goal(self, name, *ids):
        goal = panel.create_goal(self.cwd, name)
        for sid in ids:
            panel.file_session_in_goal(self.cwd, goal.id, sid)
        return goal

    def group(self):
        (g,) = panel.load_groups()
        return g

    def members(self, g, goal_id):
        goal = next(x for x in g.goals if x.id == goal_id)
        return {s.id for s in panel.goal_members(g, goal)}

    def test_child_joins_parents_goal_without_writing(self):
        self.write("root")
        goal = self.file_goal("Auth", "root")
        self.write("child", parent="root")
        before = self.file.read_text()
        g = self.group()
        self.assertEqual(self.members(g, goal.id), {"root", "child"})
        self.assertEqual(self.file.read_text(), before)
        self.assertEqual(panel.goal_of_session(g, "child").id, goal.id)
        self.assertNotIn("child", panel.load_goals()[0][self.cwd][0].sessions)

    def test_sibling_successors_both_join(self):
        # A handoff from a handoff records the original as parent.
        self.write("root")
        goal = self.file_goal("Auth", "root")
        self.write("first", parent="root")
        self.write("second", parent="root")
        self.assertEqual(self.members(self.group(), goal.id),
                         {"root", "first", "second"})

    def test_multi_hop_chain_joins(self):
        self.write("a")
        goal = self.file_goal("Auth", "a")
        self.write("b", parent="a")
        self.write("c", parent="b")
        self.write("d", parent="c")
        self.assertEqual(self.members(self.group(), goal.id),
                         {"a", "b", "c", "d"})

    def test_explicit_membership_wins(self):
        self.write("root")
        one = self.file_goal("One", "root")
        self.write("child", parent="root")
        two = self.file_goal("Two", "child")
        g = self.group()
        self.assertEqual(self.members(g, one.id), {"root"})
        self.assertEqual(self.members(g, two.id), {"child"})

    def test_grandchild_follows_nearest_explicit_ancestor(self):
        self.write("root")
        one = self.file_goal("One", "root")
        self.write("mid", parent="root")
        two = self.file_goal("Two", "mid")
        self.write("leaf", parent="mid")
        g = self.group()
        self.assertEqual(self.members(g, one.id), {"root"})
        self.assertEqual(self.members(g, two.id), {"mid", "leaf"})

    def test_loose_parent_keeps_successor_loose(self):
        self.write("root")
        goal = self.file_goal("Auth")
        self.write("child", parent="root")
        g = self.group()
        self.assertEqual(self.members(g, goal.id), set())
        self.assertIsNone(panel.goal_of_session(g, "child"))

    def test_explicit_loose_sticks_for_a_successor(self):
        self.write("root")
        goal = self.file_goal("Auth", "root")
        panel.move_session(self.cwd, "root", None)
        self.write("child", parent="root")
        g = self.group()
        self.assertEqual(self.members(g, goal.id), set())
        self.assertIsNone(panel.goal_of_session(g, "root"))
        self.assertIsNone(panel.goal_of_session(g, "child"))

    def test_moved_membership_is_inherited_as_the_goal(self):
        self.write("root")
        goal = self.file_goal("Auth")
        panel.move_session(self.cwd, "root", goal.id)
        self.write("child", parent="root")
        g = self.group()
        self.assertEqual(self.members(g, goal.id), {"root", "child"})

    def test_missing_parent_file_stays_loose(self):
        goal = self.file_goal("Auth", "gone")
        self.write("orphan", parent="gone")
        g = self.group()
        self.assertEqual(self.members(g, goal.id), set())

    def test_cycle_terminates(self):
        self.write("x", parent="y")
        self.write("y", parent="x")
        self.write("z", parent="x")
        goal = self.file_goal("Auth", "x")
        g = self.group()
        self.assertEqual(self.members(g, goal.id), {"x", "y", "z"})
        self.write("p", parent="q")
        self.write("q", parent="p")
        self.file_goal("Other")
        g = self.group()
        self.assertEqual(len(g.sessions), 5)
        self.assertEqual(self.members(g, goal.id), {"x", "y", "z"})

    def test_deep_chain_keeps_the_tip(self):
        self.write("s0")
        goal = self.file_goal("Auth", "s0")
        for n in range(1, 12):
            self.write(f"s{n}", parent=f"s{n - 1}")
        g = self.group()
        self.assertEqual(self.members(g, goal.id), {f"s{n}" for n in range(12)})

    def test_deleting_the_goal_flattens_successors(self):
        self.write("root")
        goal = self.file_goal("Auth", "root")
        self.write("child", parent="root")

        def drop(data):
            data["projects"][self.cwd] = [
                r for r in data["projects"][self.cwd] if r["id"] != goal.id]

        panel.mutate_goals(drop)
        g = self.group()
        self.assertEqual(g.goals, [])
        self.assertEqual(panel.goal_member_ids(g), set())

    def test_rows_and_list_show_successor_inside_goal(self):
        self.write("root")
        goal = self.file_goal("Auth", "root")
        self.write("child", parent="root")
        g = self.group()
        self.assertEqual(panel.goal_member_ids(g), {"root", "child"})
        base = list(panel.rows_for([g], ""))
        tiers = {goal.id: 1}
        rows = list(panel.rows_for([g], "", expanded=tiers))
        kinds = [(k, getattr(x, "id", None)) for k, _, x in rows
                 if k in ("goal", "session")]
        self.assertEqual(kinds[0], ("goal", goal.id))
        self.assertEqual({i for k, i in kinds if k == "session"},
                         {"root", "child"})
        joined = "\n".join(panel.main.list_lines([g]))
        self.assertRegex(joined, r"(?m)^  ▾ Auth  \(2\)$")
        self.assertRegex(joined, r"(?m)^    .*  child$")
        filtered = list(panel.rows_for([g], "Auth"))
        self.assertEqual(filtered, [r for r in rows if r[0] != "goal_more"])
        self.assertEqual(panel.more_hidden(base[-1]), 2)

    def test_cached_goals_are_not_mutated(self):
        self.write("root")
        self.file_goal("Auth", "root")
        self.write("child", parent="root")
        self.group()
        self.assertEqual(panel.load_goals()[0][self.cwd][0].sessions, ["root"])


class DenseTests(unittest.TestCase):
    """Two-level limits (D20) and the filter override (D25)."""

    def sess(self, sid, ts, running=False):
        s = session(sid, "/p", ts)
        if running:
            s.status = "in_progress"
        return s

    def group(self, sessions, goals=()):
        g = panel.Group("/p", sorted(sessions, key=lambda s: -s.last_ts))
        g.goals = list(goals)
        return g

    def ids(self, g, flt="", **kw):
        out = []
        for k, _, x in panel.rows_for([g], flt, **kw):
            if k == "session":
                out.append(x.id)
            elif k == "goal":
                out.append("G:" + x.id)
            elif k in ("more", "goal_more"):
                out.append(k)
        return out

    def test_project_limit_counts_goal_as_one(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(4)]
        inside = [self.sess(f"m{i}", 10 + i) for i in range(4)]
        gl = goal("g", "G", 1.0, [s.id for s in inside])
        g = self.group(loose + inside, [gl])
        gl.done = True
        self.assertEqual(self.ids(g), ["more"])
        self.assertEqual(list(panel.rows_for([g], ""))[-1][2], (5, False))
        self.assertIn("G:g", self.ids(g, expanded={"/p": 1}))
        g = self.group(loose + inside + [self.sess("x", 500)], [gl])
        ids = self.ids(g, expanded={"/p": 1})
        self.assertEqual(ids[-1], "more")
        self.assertNotIn("G:g", ids)
        gl.done = False
        self.assertIn("G:g", self.ids(g, expanded={"/p": 1}))

    def test_running_loose_pulled_past_project_limit(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(7)]
        loose[6].status = "in_progress"
        ids = self.ids(self.group(loose))
        self.assertIn("l6", ids)
        self.assertNotIn("l5", ids)
        rows = list(panel.rows_for([self.group(loose)], "", expanded={"/p": 1}))
        self.assertEqual(rows[-1][2], (1, True))

    def test_goal_with_running_member_pulled_past_project_limit(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(6)]
        m = [self.sess("m0", 5, running=True), self.sess("m1", 4)]
        gl = goal("g", "G", 1.0, ["m0", "m1"])
        ids = self.ids(self.group(loose + m, [gl]))
        self.assertEqual(ids.count("G:g"), 1)
        self.assertIn("m0", ids)
        self.assertNotIn("l5", ids)

    def test_goal_limit_and_more_row(self):
        m = [self.sess(f"m{i}", 100 - i) for i in range(5)]
        gl = goal("g", "G", 1.0, [s.id for s in m])
        g = self.group(m, [gl])
        self.assertEqual(self.ids(g), ["G:g", "goal_more"])
        self.assertEqual(
            self.ids(g, expanded={"g": 1}), ["G:g", "m0", "m1", "m2", "goal_more"]
        )
        rows = list(panel.rows_for([g], "", expanded={"g": 1}))
        self.assertEqual(rows[-1][2], (gl, 2, True))
        full = self.ids(g, expanded={"g": 2})
        self.assertEqual(full, ["G:g", "m0", "m1", "m2", "m3", "m4", "goal_more"])

    def test_running_pulled_past_goal_limit_in_order(self):
        m = [self.sess(f"m{i}", 100 - i) for i in range(6)]
        m[4].status = "in_progress"
        gl = goal("g", "G", 1.0, [s.id for s in m])
        ids = self.ids(self.group(m, [gl]), expanded={"g": 1})
        self.assertEqual(ids, ["G:g", "m0", "m1", "m2", "m4", "goal_more"])
        rows = list(panel.rows_for([self.group(m, [gl])], "", expanded={"g": 1}))
        self.assertEqual(rows[-1][2][1], 2)

    def test_filter_ignores_both_limits_and_expands_goals(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(7)]
        m = [self.sess(f"m{i}", 100 - i) for i in range(5)]
        gl = goal("g", "Work", 1.0, [s.id for s in m], collapsed=True)
        g = self.group(loose + m, [gl])
        ids = self.ids(g, "Work")
        self.assertEqual(ids, ["G:g"] + [f"m{i}" for i in range(5)])
        ids = self.ids(g, "m4")
        self.assertEqual(ids, ["G:g", "m4"])
        self.assertIn("l6", self.ids(g, "l"))
        self.assertNotIn("more", self.ids(g, "l"))

    def lines(self, g, **kw):
        items = list(panel.rows_for([g], ""))
        return panel.build_lines(items, 30, set(), "", **kw)[0]

    def test_collapsed_goal_rolls_up_running_mark(self):
        m = [self.sess("m0", 5, running=True), self.sess("m1", 4)]
        gl = goal("g", "Name", 1.0, ["m0", "m1"], collapsed=True)
        text = self.lines(self.group(m, [gl]))[1][0]
        self.assertRegex(text, r"^  ▸ Name  \(2\) +● \S+$")
        self.assertLessEqual(panel.display_width(text), 29)
        gl.collapsed = False
        text = self.lines(self.group(m, [gl]))[1][0]
        self.assertTrue(text.startswith("  ▾ Name"), text)
        gl.collapsed = True
        m[0].status = "idle"
        text = self.lines(self.group(m, [gl]))[1][0]
        self.assertNotIn("●", text)

    def test_goal_more_lines_toggle_label(self):
        m = [self.sess(f"m{i}", 100 - i) for i in range(5)]
        gl = goal("g", "G", 1.0, [s.id for s in m])
        g = self.group(m, [gl])
        self.assertEqual(self.lines(g)[-1][0].strip(), "… 5 more")
        items = list(panel.rows_for([g], "", expanded={"g": 1}))
        partial = panel.build_lines(items, 30, set(), "")[0]
        self.assertEqual(partial[-1][0].strip(), "… show less  2 more")
        items = list(panel.rows_for([g], "", expanded={"g": 2}))
        full = panel.build_lines(items, 30, set(), "")[0]
        self.assertEqual(full[-1][0].strip(), "… show less")

    def test_goal_more_key_and_cursor_follow(self):
        m = [self.sess(f"m{i}", 100 - i) for i in range(5)]
        gl = goal("g", "G", 1.0, [s.id for s in m])
        g = self.group(m, [gl])
        rows = list(panel.rows_for([g], ""))
        key = panel.row_key(rows[-1])
        self.assertEqual(key, ("goal_more", "g", "/p"))
        # Survives a re-sort that adds a newer loose session above.
        newer = self.sess("n", 900, running=True)
        g2 = self.group(m + [newer], [gl])
        rows2 = list(panel.rows_for([g2], ""))
        self.assertEqual(rows2[panel.cursor_for_key(rows2, key)][0], "goal_more")
        # A session hidden behind the goal's more row lands on it.
        hidden = ("session", "m4", "/p")
        self.assertEqual(rows[panel.cursor_for_key(rows, hidden)][0], "goal_more")
        # Once the goal is collapsed there is no more row: land on the goal.
        gl.collapsed = True
        rows3 = list(panel.rows_for([g], ""))
        self.assertEqual(rows3[panel.cursor_for_key(rows3, hidden)][0], "goal")
        self.assertEqual(panel.new_session_plan(rows[-1])[1], "g")

    def test_project_tiers_double_from_the_base_limit(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(100)]
        g = self.group(loose)
        base = panel.SESSION_LIMIT
        seen = []
        payloads = {0: (100, False), 1: (95, True), 5: (0, True)}
        for level in range(6):
            rows = list(panel.rows_for([g], "", expanded={"/p": level}))
            shown = [x.id for k, _, x in rows if k == "session"]
            seen.append(len(shown))
            self.assertEqual(
                len(shown), min(len(loose), panel.tier_cap(base, level))
            )
            self.assertEqual(rows[-1][0], "more")
            if level in payloads:
                self.assertEqual(rows[-1][2], payloads[level])
        self.assertEqual(seen, [0, 5, 15, 35, 75, 100])

    def test_goal_tiers_double_from_the_goal_limit(self):
        members = [self.sess(f"m{i}", 100 - i) for i in range(10)]
        gl = goal("g", "G", 1.0, [s.id for s in members])
        g = self.group(members, [gl])
        base = panel.GOAL_SESSION_LIMIT
        payloads = {0: (gl, 10, False), 1: (gl, 7, True), 3: (gl, 0, True)}
        for level in range(4):
            rows = list(panel.rows_for([g], "", expanded={"g": level}))
            shown = [x.id for k, _, x in rows if k == "session"]
            self.assertEqual(
                len(shown), min(len(members), panel.tier_cap(base, level))
            )
            self.assertEqual(rows[-1][0], "goal_more")
            if level in payloads:
                self.assertEqual(rows[-1][2], payloads[level])

    def test_more_row_persists_as_show_less_when_all_are_shown(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(10)]
        g = self.group(loose)
        rows = list(panel.rows_for([g], "", expanded={"/p": 2}))
        self.assertEqual(rows[-1][0], "more")
        self.assertEqual(rows[-1][2], (0, True))
        lines, _, _ = panel.build_lines(rows, 40, set(), "")
        self.assertEqual(lines[-1][0].strip(), "… show less")

    def test_no_more_row_at_the_base_tier_when_nothing_is_hidden(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(7)]
        for s in loose:
            s.status = "in_progress"
        g = self.group(loose)
        rows = list(panel.rows_for([g], ""))
        self.assertEqual(
            [r[0] for r in rows], ["group"] + ["session"] * 7
        )
        # A raised tier still offers `show less` and can step back down.
        rows = list(panel.rows_for([g], "", expanded={"/p": 1}))
        self.assertEqual(rows[-1][2], (0, True))
        lines, _, _ = panel.build_lines(rows, 40, set(), "")
        self.assertEqual(lines[-1][0].strip(), "… show less")

    def test_running_session_is_pulled_through_the_current_tier(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(40)]
        loose[20].status = "in_progress"
        g = self.group(loose)
        rows0 = list(panel.rows_for([g], ""))
        shown0 = [x.id for k, _, x in rows0 if k == "session"]
        self.assertEqual(len(shown0), 1)
        self.assertIn("l20", shown0)
        rows1 = list(panel.rows_for([g], "", expanded={"/p": 1}))
        shown1 = [x.id for k, _, x in rows1 if k == "session"]
        self.assertEqual(len(shown1), panel.tier_cap(panel.SESSION_LIMIT, 1) + 1)
        self.assertIn("l4", shown1)
        self.assertIn("l20", shown1)
        self.assertNotIn("l5", shown1)
        self.assertEqual(rows1[-1][2], (len(loose) - len(shown1), True))

    def test_tier_cursor_landing(self):
        loose = [self.sess(f"l{i}", 1000 - i) for i in range(10)]
        g = self.group(loose)
        tiers = {}
        before = list(panel.rows_for([g], "", expanded=tiers))
        more_index = next(
            i for i, item in enumerate(before) if item[0] == "more"
        )
        panel.tier_up(tiers, "/p")
        after = list(panel.rows_for([g], "", expanded=tiers))
        added = panel.first_added_key(before, after, more_index)
        self.assertEqual(added, ("session", "l0", "/p"))
        self.assertEqual(panel.cursor_for_key(after, added), more_index)
        panel.tier_down(tiers, "/p")
        hidden = list(panel.rows_for([g], "", expanded=tiers))
        self.assertEqual(
            hidden[panel.cursor_for_key(hidden, ("more", "/p"))][0], "more"
        )

    def heading(self, g, collapsed=False, w=40):
        collapsed_set = {"/p"} if collapsed else set()
        items = list(panel.rows_for([g], "", collapsed_set))
        lines, _, _ = panel.build_lines(items, w, collapsed_set, "")
        return lines[0][0]

    def test_collapsed_project_heading_rolls_up_worst_descendant(self):
        m = [self.sess("m0", 5, running=True), self.sess("m1", 4),
             self.sess("m2", 3)]
        gl = goal("g", "G", 1.0, ["m0", "m1", "m2"])
        g = self.group(m, [gl])
        self.assertRegex(self.heading(g, True), r"^▸ p  \(3\) +● +$")
        m[0].status = "needs_input"
        self.assertRegex(self.heading(g, True), r"^▸ p  \(3\) +◐ +$")
        m[2].status = "error"
        self.assertRegex(self.heading(g, True), r"^▸ p  \(3\) +✗ +$")
        # Worst-of wins wherever it sits in the project.
        m[2].status = "idle"
        m[1].status = "in_progress"
        self.assertRegex(self.heading(g, True), r"^▸ p  \(3\) +● +$")

    def test_expanded_project_heading_has_no_rollup_mark(self):
        m = [self.sess("m0", 5, running=True), self.sess("m1", 4)]
        gl = goal("g", "G", 1.0, ["m0", "m1"])
        text = self.heading(self.group(m, [gl]), False)
        self.assertEqual(text, "▾ p  (2)")
        self.assertNotIn("●", text)

    def test_project_rollup_never_shifts_the_name_or_count(self):
        m = [self.sess("m0", 5, running=True), self.sess("m1", 4)]
        gl = goal("g", "G", 1.0, ["m0", "m1"])
        g = self.group(m, [gl])
        expanded = self.heading(g, False)
        closed = self.heading(g, True)
        self.assertTrue(closed.startswith(expanded.replace("▾", "▸", 1)))
        # The mark sits in the gutter, left of the (empty) age field.
        self.assertEqual(closed.index("●"), 39 - panel.core.AGE_WIDTH - 2)
        self.assertEqual(closed.index("p"), expanded.index("p"))
        self.assertEqual(closed.index("(2)"), expanded.index("(2)"))
        # One line at every realistic width: the mark is kept, the name
        # shrinks, and the count goes before the mark when space runs out.
        for width in (12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2):
            narrow = self.heading(g, True, w=width)
            self.assertIn("●", narrow, (width, narrow))
            self.assertLessEqual(panel.display_width(narrow), width - 1)
        # The count goes first, then the empty age, the name and the arrow.
        # The mark is the last thing to survive, down to a bare glyph.
        self.assertIn("(2)", self.heading(g, True, w=15))
        self.assertNotIn("(2)", self.heading(g, True, w=14))
        self.assertIn("p", self.heading(g, True, w=6))
        self.assertEqual(self.heading(g, True, w=5), "▸  ●")
        self.assertEqual(self.heading(g, True, w=4), "▸ ●")
        self.assertEqual(self.heading(g, True, w=3), " ●")
        self.assertEqual(self.heading(g, True, w=2), "●")

    def test_done_sessions_add_no_project_rollup_mark(self):
        m = [self.sess("m0", 5), self.sess("m1", 4)]
        m[0].status = "done"
        m[1].status = "done"
        gl = goal("g", "G", 1.0, ["m0", "m1"], collapsed=True)
        gl.done = True
        self.assertEqual(self.heading(self.group(m, [gl]), True), "▸ p  (2)")


def node(gid: str, name: str, created: float, sessions=(), parent="",
         done=False, collapsed=False):
    return panel.Goal(gid, name, created, done, collapsed, list(sessions), parent)


class SliceStoreTests(GoalStoreCase):
    def records(self):
        return json.loads(self.file.read_text())["projects"]["/p"]

    def test_create_slice_round_trip_keeps_parent(self):
        goal = panel.create_goal("/p", "Goal")
        sl = panel.create_slice("/p", goal.id, "  Phase   two ")
        rec = self.records()[1]
        self.assertEqual(rec["parent"], goal.id)
        self.assertEqual(rec["name"], "Phase two")
        panel.state._goals_cache = None
        loaded = panel.load_goals()[0]["/p"][1]
        self.assertEqual((loaded.id, loaded.parent), (sl.id, goal.id))

    def test_old_file_without_parent_loads_as_top_level(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text(json.dumps({"version": 1, "projects": {"/p": [
            {"id": "old", "name": "Old", "created": 1, "done": False,
             "collapsed": False, "sessions": []},
        ]}}))
        panel.state._goals_cache = None
        goals, bad = panel.load_goals()
        self.assertFalse(bad)
        g = panel.Group("/p", [], goals["/p"])
        self.assertEqual(goals["/p"][0].parent, "")
        self.assertEqual([x.id for x in panel.goal_roots(g)], ["old"])

    def test_unknown_parent_is_top_level_and_cycles_terminate(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text(json.dumps({"version": 1, "projects": {"/p": [
            {"id": "orphan", "name": "Orphan", "created": 1, "parent": "gone",
             "sessions": []},
            {"id": "a", "name": "A", "created": 2, "parent": "b",
             "sessions": []},
            {"id": "b", "name": "B", "created": 3, "parent": "a",
             "sessions": []},
        ]}}))
        panel.state._goals_cache = None
        goals, bad = panel.load_goals()
        self.assertFalse(bad)
        g = panel.Group("/p", [], goals["/p"])
        roots = {x.id for x in panel.goal_roots(g)}
        self.assertIn("orphan", roots)
        self.assertEqual(len(roots & {"a", "b"}), 1)
        self.assertEqual(
            {x.id for x in panel.goal_subtree_goals(g, goals["/p"][1])},
            {"a", "b"},
        )

    def test_slice_names_are_unique_only_within_their_parent(self):
        one = panel.create_goal("/p", "One")
        two = panel.create_goal("/p", "Two")
        panel.create_slice("/p", one.id, "Phase")
        with self.assertRaises(panel.GoalError):
            panel.create_slice("/p", one.id, "phase")
        other = panel.create_slice("/p", two.id, "Phase")
        self.assertEqual(other.parent, two.id)
        top = panel.create_goal("/p", "Phase")
        self.assertEqual(top.parent, "")
        self.assertEqual(len(self.records()), 5)

    def test_create_slice_needs_a_live_top_level_parent(self):
        goal = panel.create_goal("/p", "Goal")
        sl = panel.create_slice("/p", goal.id, "Slice")
        with self.assertRaises(panel.GoalError):
            panel.create_slice("/p", sl.id, "Nested")
        with self.assertRaises(panel.GoalError):
            panel.create_slice("/p", "gone", "Orphan")
        self.assertEqual(len(self.records()), 2)

    def test_goal_delete_cascades_to_slices_and_flattens_sessions(self):
        goal = panel.create_goal("/p", "Goal")
        sl = panel.create_slice("/p", goal.id, "Slice")
        panel.file_session_in_goal("/p", goal.id, "direct")
        panel.file_session_in_goal("/p", sl.id, "inside")
        panel.delete_goal("/p", goal.id)
        self.assertEqual(self.records(), [])

    def test_slice_delete_keeps_its_parent_and_flattens_its_sessions(self):
        goal = panel.create_goal("/p", "Goal")
        sl = panel.create_slice("/p", goal.id, "Slice")
        panel.file_session_in_goal("/p", goal.id, "direct")
        panel.file_session_in_goal("/p", sl.id, "inside")
        panel.delete_goal("/p", sl.id)
        records = self.records()
        self.assertEqual([r["id"] for r in records], [goal.id])
        self.assertEqual(records[0]["sessions"], ["direct"])

    def test_slice_rename_is_unique_within_parent(self):
        goal = panel.create_goal("/p", "Goal")
        one = panel.create_slice("/p", goal.id, "One")
        panel.create_slice("/p", goal.id, "Two")
        with self.assertRaises(panel.GoalError):
            panel.rename_goal("/p", one.id, "two")
        panel.rename_goal("/p", one.id, "one")


class SliceRowTests(unittest.TestCase):
    def group(self):
        sessions = [
            session("l1", "/p", 300.0),
            session("d1", "/p", 100.0),
            session("a1", "/p", 500.0),
            session("a2", "/p", 50.0),
            session("b1", "/p", 200.0),
        ]
        for s in sessions:
            s.status = "needs_input"
        g = panel.Group("/p", sorted(sessions, key=lambda s: -s.last_ts))
        g.goals = [
            node("g1", "GoalName", 1.0, ["d1"]),
            node("s1", "SliceName", 2.0, ["a1", "a2"], parent="g1"),
            node("s2", "OtherSlice", 3.0, ["b1"], parent="g1"),
        ]
        return g

    def rows(self, g, flt="", **kw):
        return list(panel.rows_for([g], flt, **kw))

    def kinds(self, g, flt="", **kw):
        return [(k, getattr(x, "id", None)) for k, _, x in self.rows(g, flt, **kw)]

    def test_auto_collapse_requires_every_descendant_done_and_nonempty(self):
        s = session("x", "/p", 30)
        parent = node("g", "Goal", 1, done=True)
        child = node("s", "Slice", 2, ["x"], "g", done=True)
        g = panel.Group("/p", [s], goals=[parent, child])
        self.assertEqual(self.kinds(g), [("group", None), ("more", None)])
        s.status = "done"
        self.assertEqual(self.kinds(g), [("group", None)])
        parent.done = False
        self.assertEqual(self.kinds(g), [("group", None), ("goal", "g")])
        s.status = "idle"
        self.assertEqual(self.kinds(g)[-1], ("goal_more", None))
        child.done = False
        self.assertEqual(self.kinds(g)[-1], ("slice_more", None))
        s.status = "done"
        self.assertEqual(self.kinds(g)[-1], ("slice", "s"))
        g.sessions.clear()
        child.sessions.clear()
        for goals in ([parent, child], [parent], []):
            g.goals = goals
            rows = self.rows(g)
            self.assertEqual(len(rows), 1 + len(goals))
            lines = panel.build_lines(rows, 40, set(), "")[0]
            for text, kind, _ in lines:
                if kind != "hint":
                    self.assertIn("▾", text)

    def test_done_ancestors_need_activity_not_an_open_slice(self):
        s = session("x", "/p", 30)
        s.last_error = True
        s.status = "done"
        parent = node("g", "Goal", 1, done=True)
        child = node("s", "Slice", 2, ["x"], "g", done=True)
        sibling = node("other", "Other", 3, parent="g")
        g = panel.Group("/p", [s], goals=[parent, child, sibling])
        self.assertEqual(self.kinds(g), [("group", None), ("more", None)])
        self.assertEqual(self.rows(g)[-1][2], (1, False))

        parent.done = False
        self.assertEqual(self.kinds(g), [
            ("group", None), ("goal", "g"), ("slice", "other"),
            ("goal_more", None),
        ])
        parent.done = True
        for status, mark in (("in_progress", "●"), ("needs_input", "◐"),
                             ("error", "✗")):
            s.status = status
            self.assertEqual(self.kinds(g), [
                ("group", None), ("goal", "g"), ("slice", "other"),
                ("slice", "s"), ("session", "x"),
            ])
            for closed in (child, parent):
                closed.collapsed = True
                rows = self.rows(g)
                self.assertIs(rows[-1][2], closed)
                lines, _, _ = panel.build_lines(rows, 40, set(), "")
                self.assertIn(mark + " ✓", lines[-1][0])
                closed.collapsed = False

    def test_inactive_budget_and_refresh_keep_interleaved_recency(self):
        for key, base in (("/p", 5), ("g", 3), ("s", 3)):
            members = [session(str(i), "/p", 100 - i) for i in range(30)]
            g = panel.Group("/p", members)
            if key != "/p":
                filed = [s.id for s in members]
                if key == "g":
                    g.goals = [node("g", "Goal", 1, filed)]
                else:
                    g.goals = [node("g", "Goal", 1),
                               node("s", "Slice", 2, filed, parent="g")]
            for i, status in ((0, "error"), (2, "needs_input"), (25, "in_progress")):
                members[i].status = status
            tiers = {}
            active = {0, 2, 25}
            inactive = [i for i in range(30) if i not in active]
            for level, budget in enumerate((0, base, base * 3, base * 7)):
                tiers[key] = level
                rows = self.rows(g, expanded=tiers)
                expected = sorted(active.union(inactive[:budget]))
                self.assertEqual([int(x.id) for k, _, x in rows if k == "session"],
                                 expected, (key, level))
                idx = panel.more_row_index(rows, key)
                self.assertEqual(panel.more_hidden(rows[idx]), 30 - len(expected))
            tiers[key] = 1
            members[25].status = "idle"
            members[24].status = "error"
            rows = self.rows(g, expanded=tiers)
            self.assertEqual([x.id for k, _, x in rows if k == "session"],
                             [str(i) for i in range(base + 2)] + ["24"])
            self.assertEqual(tiers, {key: 1})

    def test_nesting_project_goal_slice_session(self):
        g = self.group()
        self.assertEqual(
            self.kinds(g),
            [("group", None), ("goal", "g1"), ("slice", "s1"),
             ("session", "a1"), ("session", "a2"), ("slice", "s2"),
             ("session", "b1"), ("session", "d1"), ("session", "l1")],
        )

    def test_goal_counts_ages_and_ranks_by_its_subtree(self):
        g = self.group()
        lines, _, _ = panel.build_lines(self.rows(g), 60, set(), "")
        goal_line = next(t for t, k, _ in lines if k == "goal")
        self.assertIn("(4)", goal_line)  # d1 + a1 + a2 + b1
        self.assertTrue(goal_line.rstrip().endswith(panel.rel_time(500.0)))
        # Goal ranks by a1 (500) above loose l1 (300).
        self.assertEqual(self.kinds(g)[1], ("goal", "g1"))

    def test_rollup_precedence_and_done_mark_in_the_gutter(self):
        g = self.group()
        g.goals[0].collapsed = True
        a1 = next(s for s in g.sessions if s.id == "a1")
        a1.status = "needs_input"
        text = next(t for t, k, _ in panel.build_lines(
            self.rows(g), 60, set(), "")[0] if k == "goal")
        self.assertRegex(text, r"\(4\) +◐ \S+$")
        a1.status = "in_progress"
        text = next(t for t, k, _ in panel.build_lines(
            self.rows(g), 60, set(), "")[0] if k == "goal")
        self.assertRegex(text, r"\(4\) +● \S+$")
        a1.status = "error"
        g.goals[0].done = True
        text = next(t for t, k, _ in panel.build_lines(
            self.rows(g), 60, set(), "")[0] if k == "goal")
        self.assertRegex(text, r"\(4\) +✗ ✓ \S+$")

    def test_project_counts_a_goal_with_slices_once(self):
        loose = [session(f"l{i}", "/p", 1000.0 - i) for i in range(4)]
        g = panel.Group("/p", loose)
        g.goals = [
            node("g", "Goal", 1.0, ["d"]),
            node("s", "Slice", 2.0, ["x"], parent="g"),
        ]
        g.sessions.extend([session("d", "/p", 10.0),
                           session("x", "/p", 11.0)])
        self.assertEqual(self.rows(g)[-1][2], (4, False))
        g.goals[0].done = True
        self.assertEqual(self.rows(g)[-1][2], (5, False))
        rows = self.rows(g, expanded={"/p": 1, "g": 1, "s": 1})
        self.assertEqual(
            [k for k, _, _ in rows],
            ["group", "session", "session", "session", "session",
             "goal", "slice", "session", "slice_more", "session",
             "goal_more", "more"],
        )
        self.assertEqual(rows[-1][2], (0, True))

    def test_goal_children_tier_from_three_and_slice_sessions_separately(self):
        sessions = [session(f"c{i}", "/p", 100.0 - i) for i in range(2)]
        slices = [node(f"s{i}", f"S{i}", i + 1,
                       sessions=[f"x{i}{j}" for j in range(2)],
                       parent="g") for i in range(3)]
        extra = [session(f"x{i}{j}", "/p", 50.0 - j) for i in range(3)
                 for j in range(2)]
        g = panel.Group("/p", sessions + extra)
        g.goals = [node("g", "Goal", 1.0, ["c0", "c1"])] + slices
        base = self.kinds(g)
        self.assertEqual(base[-1], ("goal_more", None))
        self.assertIn(("slice", "s2"), base)
        self.assertNotIn(("session", "c0"), base)
        for child in slices:
            child.done = True
        self.assertNotIn(("slice", "s2"), self.kinds(g))
        first = self.rows(g, expanded={"g": 1})
        self.assertEqual(first[-1][2][1:], (2, True))
        self.assertEqual([r[2].id for r in first if r[0] == "slice"], ["s0"])
        self.assertIn(("slice", "s2"), self.kinds(g, expanded={"g": 2}))
        # Each slice has its own budget, independent of the parent's.
        g.goals[1].sessions.extend(["x00b", "x00c"])
        g.sessions.extend([session("x00b", "/p", 1.0),
                           session("x00c", "/p", 0.5)])
        rows = self.rows(g, expanded={"g": 2, "s0": 1})
        more = next(r for r in rows if r[0] == "slice_more")
        self.assertEqual(more[2][1:], (1, True))
        full_rows = self.rows(g, expanded={"g": 2, "s0": 2})
        self.assertIn("s2", [r[2].id for r in full_rows if r[0] == "slice"])
        more = next(r for r in full_rows if r[0] == "slice_more")
        self.assertEqual(more[2][1:], (0, True))

    def test_slice_session_limit_is_three(self):
        members = [session(f"m{i}", "/p", 100.0 - i) for i in range(5)]
        g = panel.Group("/p", members)
        g.goals = [node("g", "Goal", 1.0),
                   node("s", "Slice", 2.0, [m.id for m in members],
                        parent="g")]
        self.assertEqual(self.rows(g)[-1][2], (g.goals[1], 5, False))
        rows = self.rows(g, expanded={"s": 1})
        self.assertEqual(
            [k for k, _, _ in rows],
            ["group", "goal", "slice", "session", "session", "session",
             "slice_more"],
        )
        self.assertEqual(rows[-1][2], (g.goals[1], 2, True))
        full = self.rows(g, expanded={"s": 2})
        self.assertEqual(
            [x.id for k, _, x in full if k == "session"],
            [m.id for m in members],
        )

    def test_filter_matches_slices_and_expands_both_levels(self):
        members = [session(f"m{i}", "/p", 100.0 - i) for i in range(5)]
        g = panel.Group("/p", members)
        g.goals = [node("g", "Goal", 1.0, collapsed=True),
                   node("s", "Phase two", 2.0, [m.id for m in members],
                        parent="g", collapsed=True)]
        self.assertEqual(
            self.kinds(g, "phase"),
            [("group", None), ("goal", "g"), ("slice", "s")]
            + [("session", m.id) for m in members],
        )
        g.sessions[3].name = "unique title"
        self.assertEqual(
            self.kinds(g, "unique"),
            [("group", None), ("goal", "g"), ("slice", "s"),
             ("session", "m3")],
        )
        self.assertEqual(self.kinds(g, "zzz"), [])

    def test_done_session_sinks_inside_its_slice(self):
        g = self.group()
        a1 = next(s for s in g.sessions if s.id == "a1")
        a1.status = "done"
        slice_rows = [x.id for k, _, x in self.rows(g, expanded={"s1": 1}) if k == "session"
                      and x.id in {"a1", "a2"}]
        self.assertEqual(slice_rows, ["a2", "a1"])

    def test_slice_tier_reveal_lands_on_the_first_new_row(self):
        members = [session(f"m{i}", "/p", 100.0 - i) for i in range(5)]
        g = panel.Group("/p", members)
        g.goals = [node("g", "Goal", 1.0),
                   node("s", "Slice", 2.0, [m.id for m in members],
                        parent="g")]
        tiers = {}
        before = self.rows(g, expanded=tiers)
        more_index = next(i for i, r in enumerate(before)
                          if r[0] == "slice_more")
        panel.tier_up(tiers, "s")
        after = self.rows(g, expanded=tiers)
        added = panel.first_added_key(before, after, more_index)
        self.assertEqual(added, ("session", "m0", "/p"))
        self.assertEqual(panel.cursor_for_key(after, added), more_index)
        panel.tier_down(tiers, "s")
        hidden = self.rows(g, expanded=tiers)
        self.assertEqual(
            hidden[panel.cursor_for_key(hidden, ("slice_more", "s", "/p"))][0],
            "slice_more",
        )

    def test_filter_on_goal_name_shows_its_slices(self):
        g = self.group()
        g.goals[0].collapsed = True
        self.assertEqual(
            self.kinds(g, "GoalName"),
            [("group", None), ("goal", "g1"), ("slice", "s1"),
             ("session", "a1"), ("session", "a2"), ("slice", "s2"),
             ("session", "b1"), ("session", "d1")],
        )

    def test_siblings_share_columns_at_every_level(self):
        g = self.group()
        lines, _, _ = panel.build_lines(self.rows(g), 70, set(), "")

        def cols(name):
            text = next(t for t, _, _ in lines if name in t)
            return len(text) - len(text.lstrip()), text.index(name)

        self.assertEqual(cols("p  ("), (0, 2))
        self.assertEqual(cols("GoalName"), (2, 4))
        self.assertEqual(cols("l1"), (2, 4))
        self.assertEqual(cols("SliceName"), (4, 6))
        self.assertEqual(cols("d1"), (4, 6))
        self.assertEqual(cols("a1"), (6, 8))

    def test_gutter_aligns_harness_marks_rollups_and_ages(self):
        now = time.time()
        g = self.group()
        for s, days in zip(g.sessions, (0, 2, 40, 400, 1)):
            s.last_ts = now - days * 86400
        g.sessions[0].status = "error"
        g.goals[1].collapsed = True
        g.sessions.sort(key=lambda s: -s.last_ts)
        lines, _, _ = panel.build_lines(self.rows(g), 60, set(), "")
        rows = [t for t, k, _ in lines if k in ("session", "goal", "slice")]
        self.assertTrue(all(panel.display_width(t) == 59 for t in rows), rows)
        marks = {i for t in rows for i, c in enumerate(t) if c in "π✳"}
        rollup = next(t for t in rows if "SliceName" in t)
        self.assertEqual(marks, {rollup.index("✗")})

    def roles(self, g):
        rows = self.rows(g, expanded={"s1": 1})
        lines, _, _ = panel.view.layout_lines(rows, 60, set(), "")
        return {t.strip(): role for spans, _, _ in lines for t, role in spans}

    def test_colour_means_status(self):
        g = self.group()
        by_id = {s.id: s for s in g.sessions}
        for sid, status in (("l1", "in_progress"), ("d1", "needs_input"),
                            ("a1", "error"), ("a2", "done")):
            by_id[sid].status = status
        by_id["b1"].status = "in_progress"
        roles = self.roles(g)
        self.assertEqual(roles["●"], "in_progress")
        self.assertEqual(roles["✗"], "error")
        # Only a title waiting on the user is coloured; a done one is dim.
        self.assertEqual(
            [roles[i] for i in ("l1", "d1", "a1", "a2", "b1")],
            ["text", "needs_input", "text", "dim", "text"],
        )
        self.assertEqual(roles["p"], "project")
        self.assertEqual(roles["GoalName"], "goal")
        self.assertEqual(roles["SliceName"], "text")
        self.assertEqual(roles["(4)"], "dim")
        g.goals[0].collapsed = True
        self.assertEqual(self.roles(g)["✗"], "error")  # rollup keeps its colour

    def test_role_attributes(self):
        with mock.patch.object(panel.curses, "color_pair", lambda n: n << 8):
            attr = panel.view.role_attr
            self.assertEqual(attr("in_progress"), 1 << 8)
            self.assertEqual(attr("needs_input"), 3 << 8)
            self.assertEqual(attr("idle"), panel.curses.A_DIM)
            self.assertEqual(attr("done"), panel.curses.A_DIM)
            self.assertEqual(attr("text"), panel.curses.A_NORMAL)

    def test_list_nests_slices_and_counts_the_subtree(self):
        g = self.group()
        out = panel.main.list_lines([g])
        joined = "\n".join(out)
        self.assertRegex(joined, r"(?m)^  ▾ GoalName  \(4\)$")
        self.assertRegex(joined, r"(?m)^    ▾ SliceName  \(2\)$")
        self.assertRegex(joined, r"(?m)^      .*  a1$")
        self.assertRegex(joined, r"(?m)^    .*  d1$")

if __name__ == "__main__":
    unittest.main(verbosity=2)


class NewBoxTests(GoalStoreCase):
    BOTH = ["pi", "claude"]

    def row(self, kind, item=None):
        g = panel.Group(cwd="/p", sessions=[session("a", "/p", 1.0)])
        return (kind, g, item)

    def tree(self):
        loose = session("loose", "/p", 1.0)
        member = session("member", "/p", 2.0)
        g = panel.Group(cwd="/p", sessions=[member, loose])
        gl = panel.Goal("g1", "G", 0.5, sessions=["member"])
        sl = panel.Goal("s1", "S", 0.4, parent="g1")
        g.goals = [gl, sl]
        return g, gl, sl, loose, member

    def test_decision_by_row_kind(self):
        for kind, expected in (
            ("group", True), ("goal", True), ("slice", True),
            ("session", False), ("goal_more", False), ("slice_more", False),
            ("more", False),
        ):
            self.assertEqual(
                panel.should_open_new_box(self.row(kind), self.BOTH),
                expected, kind,
            )
        self.assertFalse(panel.should_open_new_box(None, self.BOTH))

    def test_one_harness_still_opens_on_project_and_goal_rows(self):
        for kind in ("group", "goal"):
            self.assertTrue(
                panel.should_open_new_box(self.row(kind), ["pi"]), kind
            )
            self.assertTrue(
                panel.should_open_new_box(self.row(kind), []), kind
            )
        self.assertFalse(
            panel.should_open_new_box(self.row("slice"), ["pi"])
        )

    def test_one_harness_box_still_draws_goal_section(self):
        _result, _scr, win, _nw = self.run_box([27], installed=["pi"])
        drawn = " ".join(c.args[2] for c in win.addnstr.call_args_list)
        self.assertIn("New goal", drawn)
        self.assertIn("π Pi", drawn)
        self.assertNotIn("Claude Code", drawn)
        g, gl, _sl, _loose, _member = self.tree()
        drawn = " ".join(
            c.args[2]
            for c in self.run_box(
                [27], installed=["pi"], row=("goal", g, gl)
            )[2].addnstr.call_args_list
        )
        self.assertIn("New slice", drawn)

    def test_n_shortcut_skips_the_box(self):
        for row in (self.row("group"), self.row("goal")):
            self.assertTrue(panel.should_open_new_box(row, self.BOTH))
            self.assertFalse(
                panel.should_open_new_box(
                    row, self.BOTH, panel.NEW_NO_PICKER_KEY
                )
            )
            self.assertFalse(panel.should_open_new_box(row, self.BOTH, ord("N")))

    def test_goal_item_is_contextual(self):
        g, gl, sl, loose, member = self.tree()
        self.assertEqual(panel.new_box_goal_action(("group", g, None)), "goal")
        self.assertEqual(panel.new_box_goal_action(("goal", g, gl)), "slice")
        self.assertIsNone(panel.new_box_goal_action(("slice", g, sl)))
        self.assertEqual(panel.new_box_goal_action(("session", g, loose)), "goal")
        self.assertEqual(panel.new_box_goal_action(("session", g, member)), "slice")
        self.assertEqual(
            panel.new_box_sections(("slice", g, sl)),
            [panel.NEW_BOX_HARNESSES],
        )
        self.assertEqual(
            panel.new_box_sections(("goal", g, gl)),
            [panel.NEW_BOX_GOAL, panel.NEW_BOX_HARNESSES],
        )

    def test_preselection_matches_inference(self):
        self.assertEqual(panel.picker_start("claude", self.BOTH), 1)
        self.assertEqual(panel.picker_start("pi", self.BOTH), 0)
        with mock.patch.object(panel.panes, "default_harness", return_value="claude"):
            self.assertEqual(panel.picker_start(None, self.BOTH), 1)
        self.assertEqual(panel.picker_start("claude", ["pi"]), 0)

    def test_installed_harnesses_follow_harness_order(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(
            os.environ, HOME=home, PATH=home, SASSY_CODE_NEW_HARNESS=""
        ):
            os.environ.pop("PI_PROFILES_STATE_DIR", None)
            claude = Path(home) / "claude"
            claude.touch(mode=0o700)
            shim = Path(home) / ".sassywares/pi-profiles/bin/pi"
            shim.mkdir(parents=True)
            self.assertEqual(panel.installed_harnesses(), ["claude"])
            shim.rmdir()
            shim.symlink_to(Path(home) / "router")
            self.assertEqual(panel.installed_harnesses(), ["claude"])
            shim.touch(mode=0o600)
            self.assertEqual(panel.default_harness(), "claude")
            shim.chmod(0o700)
            self.assertEqual(panel.installed_harnesses(), list(panel.core.HARNESS))
            self.assertEqual(panel.default_harness(), "pi")

    def test_pi_shim_override_is_exclusive_and_never_relative(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(
            os.environ, HOME=home, PATH=home, PI_PROFILES_STATE_DIR=""
        ):
            default = Path(home) / ".sassywares/pi-profiles/bin/pi"
            legacy = Path(home) / ".pi/profiles-bin/pi"
            custom = Path(home) / "custom state/bin/pi"
            for shim in (legacy, default, custom):
                shim.parent.mkdir(parents=True)
                shim.touch(mode=0o700)
            self.assertEqual(panel.panes._pi_shim(), str(default))
            default.chmod(0o600)
            self.assertEqual(panel.panes._pi_shim(), str(legacy))

            root = custom.parent.parent
            os.environ["PI_PROFILES_STATE_DIR"] = str(root)
            self.assertEqual(panel.panes._pi_shim(), str(custom))
            colon = Path(home) / "bad:state"
            colon.symlink_to(root)
            for invalid in (os.path.relpath(root), str(colon), "~/bad:state",
                            f"{root}/../custom state", "~/custom state/../custom state"):
                with self.subTest(invalid=invalid):
                    os.environ["PI_PROFILES_STATE_DIR"] = invalid
                    self.assertEqual(panel.installed_harnesses(), [])
            os.environ["PI_PROFILES_STATE_DIR"] = "~/custom state"
            custom.chmod(0o600)
            self.assertEqual(panel.installed_harnesses(), [])

    def test_key_handling_both_sections(self):
        state = panel.new_box_start(self.row("group"), self.BOTH)
        # Focus starts on Harnesses so Enter keeps starting the session.
        self.assertEqual(
            state["sections"][state["section"]], panel.NEW_BOX_HARNESSES
        )
        state, action = panel.new_box_key(state, self.BOTH, 9)  # Tab
        self.assertEqual(state["sections"][state["section"]], panel.NEW_BOX_GOAL)
        state, action = panel.new_box_key(state, self.BOTH, curses.KEY_ENTER)
        self.assertEqual(action, "goal")
        state, action = panel.new_box_key(state, self.BOTH, ord("j"))
        self.assertEqual(
            (state["sections"][state["section"]], state["harness"], action),
            (panel.NEW_BOX_HARNESSES, 0, ""),
        )
        state, action = panel.new_box_key(state, self.BOTH, ord("j"))
        self.assertEqual((state["harness"], action), (1, ""))
        state, action = panel.new_box_key(state, self.BOTH, curses.KEY_DOWN)
        self.assertEqual(state["harness"], 1)
        state, action = panel.new_box_key(state, self.BOTH, ord("k"))
        self.assertEqual(state["harness"], 0)
        state, action = panel.new_box_key(state, self.BOTH, ord("2"))
        self.assertEqual((state["harness"], action), (1, "harness"))
        state, action = panel.new_box_key(state, self.BOTH, 10)
        self.assertEqual(action, "harness")
        self.assertEqual(
            panel.new_box_key(state, self.BOTH, ord("3"))[1], ""
        )
        for cancel in (27, ord("q"), 3):
            self.assertEqual(
                panel.new_box_key(state, self.BOTH, cancel)[1], "cancel"
            )

    def test_vertical_navigation_crosses_sections(self):
        for up in (curses.KEY_UP, ord("k")):
            state = panel.new_box_start(self.row("group"), self.BOTH)
            state, action = panel.new_box_key(state, self.BOTH, up)
            self.assertEqual(action, "")
            self.assertEqual(
                state["sections"][state["section"]], panel.NEW_BOX_GOAL
            )
        for down in (curses.KEY_DOWN, ord("j")):
            state = panel.new_box_start(self.row("group"), self.BOTH)
            state, action = panel.new_box_key(state, self.BOTH, 9)  # to Goal
            state, action = panel.new_box_key(state, self.BOTH, down)
            self.assertEqual(action, "")
            self.assertEqual(
                state["sections"][state["section"]], panel.NEW_BOX_HARNESSES
            )
            self.assertEqual(state["harness"], 0)  # lands on the first
        # Inside Harnesses the old up/down clamping still holds.
        state = panel.new_box_start(self.row("group"), self.BOTH)
        state, _ = panel.new_box_key(state, self.BOTH, curses.KEY_DOWN)
        self.assertEqual(
            (state["sections"][state["section"]], state["harness"]),
            (panel.NEW_BOX_HARNESSES, 1),
        )
        state, _ = panel.new_box_key(state, self.BOTH, curses.KEY_DOWN)
        self.assertEqual(state["harness"], 1)
        # A slice box has no Goal item: up from the first harness stays put.
        state = panel.new_box_start(self.row("slice"), self.BOTH)
        state, _ = panel.new_box_key(state, self.BOTH, curses.KEY_UP)
        self.assertEqual(
            (state["sections"][state["section"]], state["harness"]),
            (panel.NEW_BOX_HARNESSES, 0),
        )

    def test_left_and_right_do_nothing_in_the_box(self):
        for key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            state = panel.new_box_start(self.row("group"), self.BOTH)
            state, action = panel.new_box_key(state, self.BOTH, key)
            self.assertEqual(action, "")
            self.assertEqual(
                state["sections"][state["section"]], panel.NEW_BOX_HARNESSES
            )
            state, action = panel.new_box_key(state, self.BOTH, 9)  # to Goal
            state, action = panel.new_box_key(state, self.BOTH, key)
            self.assertEqual(action, "")
            self.assertEqual(
                state["sections"][state["section"]], panel.NEW_BOX_GOAL
            )

    def test_goal_section_picks_with_enter_or_one(self):
        state = panel.new_box_start(self.row("group"), self.BOTH)
        state, _ = panel.new_box_key(state, self.BOTH, 9)  # Tab to Goal
        self.assertEqual(
            state["sections"][state["section"]], panel.NEW_BOX_GOAL
        )
        self.assertEqual(
            panel.new_box_key(state, self.BOTH, ord("1"))[1], "goal"
        )
        self.assertEqual(
            panel.new_box_key(state, self.BOTH, 10)[1], "goal"
        )

    def test_lines_are_one_per_item(self):
        g, gl, _sl, _loose, _member = self.tree()
        goal_lines = panel.new_box_lines(
            panel.new_box_start(("goal", g, gl), self.BOTH), self.BOTH
        )
        self.assertEqual(
            [text for text, _sec, _ in goal_lines],
            [" + New slice", "", " 1 π Pi", " 2 ✳ Claude Code"],
        )
        slice_lines = panel.new_box_lines(
            panel.new_box_start(("slice", g, _sl), self.BOTH), self.BOTH
        )
        self.assertEqual(
            [text for text, _sec, _ in slice_lines],
            [" 1 π Pi", " 2 ✳ Claude Code"],
        )

    def test_goal_item_aligns_with_the_harness_rows(self):
        g, gl, _sl, _loose, _member = self.tree()
        lines = panel.new_box_lines(
            panel.new_box_start(("goal", g, gl), self.BOTH), self.BOTH
        )
        goal = next(t for t, sec, _ in lines if sec == panel.NEW_BOX_GOAL)
        harness = next(t for t, sec, _ in lines if sec == panel.NEW_BOX_HARNESSES)
        # ASCII `+` plus one space: the marker starts in the harness index
        # column and the label starts in the glyph column.
        self.assertEqual(panel.display_width(goal[:goal.index("+")]), 1)
        self.assertEqual(panel.display_width(goal[:goal.index("New")]), 3)
        self.assertEqual(
            panel.display_width(harness[:harness.index("1")]), 1
        )
        self.assertEqual(
            panel.display_width(harness[:harness.index("π")]), 3
        )

    def drawn(self, row=None, installed=None, size=(24, 30)):
        """Box content lines actually passed to addnstr, and inner width."""
        _result, _scr, win, nw = self.run_box(
            [27], row=row, installed=installed, size=size
        )
        calls = win.addnstr.call_args_list[1:]  # call 0 is the title row
        return [c.args[2] for c in calls], nw.call_args.args[1] - 2

    def test_exact_rendered_lines_with_a_divider_between_sections(self):
        lines, width = self.drawn()
        rule = panel.divider_text(width + 2)
        self.assertEqual(
            [line.rstrip() for line in lines],
            [" + New goal", rule, " 1 π Pi", " 2 ✳ Claude Code"],
        )
        self.assertTrue(
            all(panel.display_width(line) == width
                for line in lines if line != rule)
        )
        # One real rule between the two sections, no blank gap line.
        self.assertEqual(lines.count(rule), 1)
        self.assertEqual(lines.index(rule), 1)
        self.assertNotIn(" " * width, lines)
        self.assertEqual(lines[1][0], "├")
        self.assertEqual(lines[1][-1], "┤")

    def test_divider_is_not_a_pickable_item_in_the_new_box(self):
        lines = panel.new_box_lines(
            panel.new_box_start(self.row("group"), self.BOTH), self.BOTH
        )
        self.assertEqual(lines[1], ("", panel.PICKER_DIVIDER, -1))
        self.assertIs(
            panel.new_box_mouse_pick(
                panel.new_box_start(self.row("group"), self.BOTH),
                1, self.BOTH,
            ),
            panel._PICKER_STAY,
        )

    def test_goal_label_has_no_ellipsis_at_narrow_widths(self):
        for width in (24, 30, 34, 40):
            with self.subTest(width=width):
                lines, _inner = self.drawn(size=(24, width))
                self.assertIn(" + New goal", [line.rstrip() for line in lines])
                self.assertNotIn("…", "".join(lines))
        g, gl, _sl, _loose, _member = self.tree()
        lines, _inner = self.drawn(row=("goal", g, gl), size=(24, 24))
        self.assertIn(" + New slice", [line.rstrip() for line in lines])
        self.assertNotIn("…", "".join(lines))

    def run_box(self, keys, size=(24, 30), row=None, installed=None,
                hint=None, sections=None):
        scr = mock.Mock()
        scr.getmaxyx.return_value = size
        win = mock.Mock()
        win.getch.side_effect = keys
        with mock.patch.object(curses, "newwin", return_value=win) as nw:
            result = panel.new_box(
                scr, row or self.row("group"), installed or self.BOTH,
                hint, sections,
            )
        return result, scr, win, nw

    def test_box_move_and_enter(self):
        result, _, win, _ = self.run_box([ord("j"), 10])
        self.assertEqual(
            result, {"action": "harness", "harness": "claude"}
        )
        drawn = " ".join(c.args[2] for c in win.addnstr.call_args_list)
        self.assertIn("+ New goal", drawn)
        self.assertIn("π Pi", drawn)
        self.assertIn("✳ Claude Code", drawn)

    def test_box_digit_pick_and_preselected_enter(self):
        self.assertEqual(
            self.run_box([ord("2")])[0]["harness"], "claude"
        )
        self.assertEqual(
            self.run_box([10], hint="claude")[0]["harness"], "claude"
        )
        self.assertEqual(
            self.run_box([ord("1")], hint="claude")[0]["harness"], "pi"
        )

    def test_box_cancel(self):
        for keys in ([27], [ord("j"), ord("q")], [3]):
            self.assertIsNone(self.run_box(keys)[0])

    def test_box_survives_resize_and_ticks(self):
        result, scr, _, _nw = self.run_box(
            [curses.KEY_RESIZE, -1, 10]
        )
        # A resize and a refresh tick are redrawn, never treated as answers.
        self.assertEqual(result, {"action": "harness", "harness": "pi"})
        scr.getch.assert_not_called()  # keys come from the box, not stdscr

    def test_box_keyboard_interrupt_cancels_and_restores(self):
        scr = mock.Mock()
        scr.getmaxyx.return_value = (24, 30)
        win = mock.Mock()
        win.getch.side_effect = KeyboardInterrupt
        with mock.patch.object(curses, "newwin", return_value=win):
            self.assertIsNone(
                panel.new_box(scr, self.row("group"), self.BOTH)
            )
        scr.touchwin.assert_called()

    def test_box_keyboard_interrupt_in_repaint_never_escapes(self):
        # A Ctrl-C that lands in the finally repaint (after a cancel or a
        # pick) is contained like one landing in the draw or key handling: no
        # escape to the main loop, so no detach or spawn, and the box's own
        # answer is returned unchanged.
        for keys, expected in (
            ([27], None),
            ([ord("2")], {"action": "harness", "harness": "claude"}),
        ):
            scr = mock.Mock()
            scr.getmaxyx.return_value = (24, 30)
            scr.touchwin.side_effect = KeyboardInterrupt
            scr.refresh.side_effect = KeyboardInterrupt
            win = mock.Mock()
            win.getch.side_effect = keys
            with mock.patch.object(curses, "newwin", return_value=win), \
                    mock.patch.object(panel.actions, "detach_panel") as detach, \
                    mock.patch.object(panel.actions, "new_session") as spawn:
                self.assertEqual(
                    panel.new_box(scr, self.row("group"), self.BOTH),
                    expected,
                )
            detach.assert_not_called()
            spawn.assert_not_called()
            scr.touchwin.assert_called()
            scr.refresh.assert_called()  # one interrupt does not skip it

    def test_box_cancels_when_it_cannot_draw(self):
        scr = mock.Mock()
        scr.getmaxyx.return_value = (24, 30)
        with mock.patch.object(curses, "newwin", side_effect=curses.error):
            result = panel.new_box(
                scr, self.row("group"), self.BOTH, "claude"
            )
        self.assertIsNone(result)
        scr.getch.assert_not_called()
        scr.getmaxyx.return_value = (2, 4)  # too small for any box
        with mock.patch.object(curses, "newwin") as nw:
            result = panel.new_box(scr, self.row("group"), self.BOTH)
        self.assertIsNone(result)
        nw.assert_not_called()

    def run_flow(self, keys, prompt="Phase work", row=None,
                 container=panel._DERIVE_CONTAINER):
        scr = mock.Mock()
        scr.getmaxyx.return_value = (24, 30)
        win = mock.Mock()
        win.getch.side_effect = keys
        with mock.patch.object(curses, "newwin", return_value=win), \
                mock.patch.object(
                    panel.actions, "prompt_line", return_value=prompt
                ) as prompt_line:
            result = panel.new_box_flow(
                scr, row or self.row("group"), self.BOTH, container=container
            )
        return result, prompt_line

    def test_goal_harness_name_creates_goal_and_targets_it(self):
        result, prompt_line = self.run_flow([9, 10, 10])
        harness, container, notices, created = result
        self.assertEqual(harness, "pi")
        self.assertTrue(created)
        self.assertIn("created goal", notices[0])
        goal_record = panel.load_goals()[0]["/p"][0]
        self.assertEqual(goal_record.id, container)
        self.assertEqual(goal_record.name, "Phase work")
        prompt_line.assert_called_once_with(
            mock.ANY, "goal name: ", ""
        )

    def test_refused_empty_name_creates_nothing(self):
        before = self.file.read_text() if self.file.exists() else None
        result, _ = self.run_flow([9, 10, 10], prompt="   ")
        harness, container, notices, created = result
        self.assertEqual(harness, "")
        self.assertIsNone(container)
        self.assertFalse(created)
        self.assertEqual(notices, ["goal needs a name"])
        after = self.file.read_text() if self.file.exists() else None
        self.assertEqual(after, before)

    def test_refused_duplicate_name_creates_nothing(self):
        panel.create_goal("/p", "Phase work")
        before = self.file.read_text()
        result, _ = self.run_flow([9, 10, 10], prompt="phase WORK")
        harness, container, notices, created = result
        self.assertEqual(harness, "")
        self.assertIsNone(container)
        self.assertFalse(created)
        self.assertIn("already exists", notices[0])
        self.assertEqual(self.file.read_text(), before)

    def test_goal_row_goal_creates_a_slice(self):
        gl = panel.create_goal("/p", "G")
        g = panel.Group("/p", [session("member", "/p", 2.0)])
        g.goals = [gl]
        result, _ = self.run_flow(
            [9, 10, ord("j"), 10], prompt="Slice one",
            row=("goal", g, gl),
        )
        harness, container, notices, created = result
        self.assertEqual(harness, "claude")
        self.assertTrue(created)
        self.assertIn("created slice", notices[0])
        record = next(
            x for x in panel.load_goals()[0]["/p"] if x.id == container
        )
        self.assertEqual((record.name, record.parent), ("Slice one", gl.id))

    def test_cancel_at_each_of_the_three_steps(self):
        before = self.file.read_text() if self.file.exists() else None
        # Box itself.
        self.assertIsNone(self.run_flow([27])[0])
        # Harness step after choosing the Goal item.
        self.assertIsNone(self.run_flow([9, 10, 27])[0])
        # Name prompt after choosing the harness.
        self.assertIsNone(self.run_flow([9, 10, 10], prompt=None)[0])
        after = self.file.read_text() if self.file.exists() else None
        self.assertEqual(after, before)

    def test_corrupt_store_starts_loose_with_a_warning(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text("{ nope")
        panel.state._goals_cache = None
        result, _ = self.run_flow([9, 10, 10])
        harness, container, notices, created = result
        self.assertEqual(harness, "pi")
        self.assertIsNone(container)
        self.assertFalse(created)
        self.assertIn("unreadable", notices[0])
        self.assertIn("started loose", notices[0])
        self.assertEqual(self.file.read_text(), "{ nope")

    def test_unwritable_store_starts_loose_with_a_warning(self):
        before = self.file.read_text() if self.file.exists() else None
        with mock.patch.object(
            os, "replace",
            side_effect=OSError(errno.ENOSPC, "No space left on device"),
        ):
            result, _ = self.run_flow([9, 10, 10])
        harness, container, notices, created = result
        self.assertEqual(harness, "pi")
        self.assertIsNone(container)
        self.assertFalse(created)
        self.assertIn("could not save goal", notices[0])
        self.assertIn("started loose", notices[0])
        after = self.file.read_text() if self.file.exists() else None
        self.assertEqual(after, before)

    def test_harness_item_keeps_the_row_target(self):
        g, gl, _sl, _loose, _member = self.tree()
        result, _ = self.run_flow([10], row=("goal", g, gl))
        self.assertEqual(result, ("pi", gl.id, [], False))

    def test_explicit_none_container_stays_loose_on_a_goal_row(self):
        # The sentinel derives the row's goal id; an explicit None is the
        # caller's "loose" target and must not be treated as a missing one.
        g, gl, _sl, _loose, _member = self.tree()
        loose, _ = self.run_flow(
            [10], row=("goal", g, gl), container=None
        )
        self.assertEqual(loose, ("pi", None, [], False))
        derived, _ = self.run_flow([10], row=("goal", g, gl))
        self.assertEqual(derived, ("pi", gl.id, [], False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
