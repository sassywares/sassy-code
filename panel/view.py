"""Drawing the panel: footer, list layout and the screen-line hit map.

`layout_lines()` turns rows into single lines of (text, role) spans, which
`draw()` paints, returning the drawn screen-line -> row/item map the mouse
hit-tests against; `build_lines()` is the same layout as plain text. Every row
is `mark name`, two columns deeper per level, so siblings align whatever their
kind. A right-hand gutter holds the harness mark, or a collapsed container's
rollup, beside the age.
"""
from __future__ import annotations

import curses
import re
import zlib

from panel import core, goals as _goals, keymap as _keymap
from panel import panes as _panes, rows as _rows
from panel.core import Goal, Group, PaneInfo, Session


def footer_items(row: tuple | None, tier_action=None) -> tuple[str, ...]:
    """The exact footer hints for the highlighted row's keymap scope (D14)."""
    return _keymap.footer_items(row, tier_action)


def footer_lines(items, w: int) -> list[str]:
    """Wrap footer items into as many lines as the panel width needs."""
    width = max(1, w - 1)
    lines: list[str] = []
    line = ""
    for item in items:
        candidate = item if not line else f"{line}  {item}"
        if len(candidate) <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = item
    if line:
        lines.append(line)
    return lines


class HitMap(dict):
    """Screen-line rows plus the cells actually painted as tier actions."""

    def __init__(self):
        super().__init__()
        self.actions: dict[tuple[int, int], str] = {}


def hit_test(hits: dict[int, tuple | None], y: int):
    """The row drawn at screen line *y*, or None for a hint, gap or off-panel."""
    return hits.get(y)


def empty_goal_order(
    g: Group, children: dict[str, list[Goal]] | None = None
) -> list[Goal]:
    """The project's empty containers, oldest first (D16).

    Computed once per draw so each hint line does not rescan every goal. A goal
    holding slices is not empty even when no session sits directly in it.
    """
    if children is None:
        children = _goals.goal_tree(g)[0]
    return sorted(
        (
            x
            for x in g.goals
            if not _goals.goal_subtree_members(g, x, children)
            and not _goals.goal_children(g, x, children)
        ),
        key=lambda x: (x.created, x.id),
    )


def goal_hint(
    g: Group, goal: Goal, empties: list[Goal] | None = None
) -> str:
    """A sarcastic nudge, distinct among the project's empty goals and slices.

    *empties* is the project's empty-container order from `empty_goal_order()`;
    without it the order is built here. Each empty container starts at
    crc32(id) and walks forward to the first line no older empty container
    holds, so a node keeps its line until an older empty one gains a session.
    With more empty nodes than lines the walk wraps and lines repeat.
    """
    if empties is None:
        empties = empty_goal_order(g)
    n = len(_goals.GOAL_HINTS)
    taken: set[int] = set()
    for x in empties:
        i = zlib.crc32(x.id.encode()) % n
        if len(taken) < n:
            while i in taken:
                i = (i + 1) % n
        if x.id == goal.id:
            return _goals.GOAL_HINTS[i]
        taken.add(i)
    return _goals.GOAL_HINTS[zlib.crc32(goal.id.encode()) % n]


def session_root(s: Session, sessions: dict[str, Session]) -> str:
    """Id of the top-most ancestor recorded for a session.

    Handoff children may parent the session the Pi process was started with
    rather than their immediate predecessor, so siblings can share a root.
    """
    by_path = {x.path: x for x in sessions.values() if x.path}
    current = s
    seen = {s.id}
    for _ in range(8):
        parent = by_path.get(current.parent_path) if current.parent_path else None
        if parent is None or parent.id in seen:
            break
        current = parent
        seen.add(current.id)
    return current.id


def follow_viewer_switch(
    selected,
    presented: str,
    panes: list[PaneInfo],
    groups: list[Group],
    viewer: str,
):
    """Move the highlight to the session the viewer's pane now runs.

    `/handoff`, `/fork`, and `/clone` replace the session inside the viewer's
    Pi process, so the pane is re-tagged with the successor while the panel's
    recorded current session still names the replaced one. Only follow when the
    highlight is on that presented session, so browsing another row is never
    interrupted. The successor must be newer and share the presented session's
    handoff lineage: a handoff from a handoff can parent the original session,
    which makes the new session a sibling rather than a child.
    """
    if not presented or not selected or selected[0] != "session":
        return selected, presented
    if selected[1] != presented:
        return selected, presented
    tag = next((p.tag for p in panes if p.id == viewer), "")
    if not tag or tag == presented:
        return selected, presented
    sessions = _panes.session_index(groups)
    current = sessions.get(presented)
    target = sessions.get(tag)
    if current is None or target is None:
        return selected, presented
    if target.created <= current.created:
        return selected, presented
    if session_root(current, sessions) != session_root(target, sessions):
        return selected, presented
    return ("session", target.id, target.cwd), target.id


def session_depths(
    g: Group, parents: dict[str, str] | None = None
) -> dict[str, int]:
    """Session id -> container depth: 0 loose, 1 directly in a goal, 2 slice."""
    if parents is None:
        parents = _goals._normalized_parents(
            g.goals, lambda gl: gl.id, lambda gl: gl.parent
        )
    depths: dict[str, int] = {}
    for goal in g.goals:
        depth = 2 if parents.get(goal.id) else 1
        for sid in goal.sessions:
            depths[sid] = max(depths.get(sid, 0), depth)
    return depths


def highlighted_row(rows: list[tuple], cursor: int) -> tuple | None:
    """The row under the cursor, or None when the cursor is out of range."""
    return rows[cursor] if 0 <= cursor < len(rows) else None


Span = tuple[str, str]  # (text, role); `role_attr()` maps a role to curses

# A rolled-up mark is painted like the status it stands for.
MARK_ROLE = {mark: status for status, (mark, _) in core.STATUS.items()}


def role_attr(role: str) -> int:
    """Curses attributes for a span role: colour means status, dim means minor."""
    if role in ("dim", "hide", "show"):
        return curses.A_DIM
    if role == "project":
        return curses.A_BOLD | curses.color_pair(4)
    if role == "goal":
        return curses.A_BOLD
    if role in core.STATUS:
        pair = core.STATUS[role][1]
        return curses.color_pair(pair) if pair else curses.A_DIM
    return curses.A_NORMAL


def fit_row(
    avail: int, prefix: str, name: str, count: str, marks: str, age: str,
    keep_marks: bool,
) -> tuple[str, str, str, str]:
    """(prefix, name, count, gutter) shrunk to *avail* columns.

    The name truncates first, then the count, the age and the marks go. With
    *keep_marks* (a container's rollup) the marks outlive even the name.
    """
    width = core.display_width
    gutter = f"{marks} {age}" if marks or age.strip() else ""
    floor = min(4, width(name))
    for tail, right in ((count, gutter), ("", gutter), ("", marks)):
        room = avail - width(prefix + tail) - (width(right) + 1 if right else 0)
        if room >= floor:
            return prefix, core.truncate_cols(name, room), tail, right
    if keep_marks and marks:
        if width(prefix + marks) > avail:
            prefix = ""
        return prefix, "", "", core.truncate_cols(marks, avail)
    return prefix, core.truncate_cols(name, avail - width(prefix)), "", ""


def tier_spans(row: tuple, avail: int) -> list[Span]:
    """Shorten labels together, sacrificing indentation before the count."""
    actions = _rows.tier_actions(row)
    count = _rows.more_hidden(row)
    level = {"more": 1, "goal_more": 2, "slice_more": 3}[row[0]]
    indent = " " * (core.INDENT * level)
    marked = indent + "… "
    compact = f"+{count}"
    for prefix, less, gap, more in (
        (marked, "show less", "  ", f"{count} more"),
        (marked, "less", "  ", compact),
        (marked, "less", " ", compact),
        (indent, "less", "  ", compact),
        ("", "less", " ", compact),
        ("", "-", " ", compact),
        ("", "-", "", compact),
        ("", "-", " ", "+"),
        ("", "-", "", "+"),
    ):
        spans = [(prefix, "dim")] if prefix else []
        if "hide" in actions:
            spans.append((less, "hide"))
        if len(actions) == 2 and gap:
            spans.append((gap, "dim"))
        if "show" in actions:
            spans.append((more, "show"))
        if sum(core.display_width(t) for t, _ in spans) <= avail:
            return spans
    return [("-", "hide")]  # a single available cell


def layout_lines(
    items,
    w: int,
    collapsed: set[str],
    flt: str,
    labels: dict[str, str] | None = None,
    trees: dict[int, tuple[dict[str, list[Goal]], dict[str, str]]] | None = None,
):
    """Lay out items into single display lines (one line per item).

    Returns (lines, starts, heights) where each line is
    (spans, kind, item_index) and starts/heights map an item index to its
    first line and line count. Project groups are separated by a blank gap.
    Gutter marks end in one column and ages in another, on every row.
    """
    if not labels:
        labels = _rows.canonical_group_names([g for _, g, _ in items])
    lines: list[tuple[list[Span], str, int]] = []
    starts: dict[int, int] = {}
    heights: dict[int, int] = {}
    maps = {} if trees is None else trees
    depths: dict[int, dict[str, int]] = {}
    empty_orders: dict[int, list[Goal]] = {}
    avail = max(1, w - 1)

    def tree(g: Group) -> tuple[dict[str, list[Goal]], dict[str, str]]:
        """This group's adjacency map, shared for one draw (D15)."""
        if id(g) not in maps:
            maps[id(g)] = _goals.goal_tree(g)
        return maps[id(g)]

    # Every raised tier has a show-less action, even with no hidden rows.
    raised = {}
    members: dict[int, list[Session]] = {}
    ages: dict[int, str] = {}
    for idx, (kind, g, s) in enumerate(items):
        if kind in ("more", "goal_more", "slice_more") and s[-1]:
            raised[_rows.more_key(kind, g, s)] = 1
        elif kind == "session":
            ages[idx] = core.rel_time(s.last_ts)
        elif kind in ("goal", "slice"):
            children_of, _ = tree(g)
            members[idx] = _goals.goal_subtree_members(g, s, children_of)
            ages[idx] = core.rel_time(
                _rows.goal_age_ts(g, s, members[idx], children_of)
            )
    age_w = max([core.AGE_WIDTH, *map(len, ages.values())])

    def add_row(
        idx: int, kind: str, level: int, mark: Span, name: Span,
        count: str = "", marks: str = "",
    ) -> None:
        indent = " " * (core.INDENT * level)
        prefix, text, tail, gutter = fit_row(
            avail, f"{indent}{mark[0]} ", name[0], count, marks,
            ages.get(idx, "").rjust(age_w), kind != "session",
        )
        spans = [(prefix, mark[1]), (text, name[1]), (tail, "dim")]
        if gutter:
            used = sum(core.display_width(t) for t, _ in spans)
            pad = avail - used - core.display_width(gutter)
            spans.append((" " * pad, "text"))
            spans += [
                (c, "dim" if kind == "session" else MARK_ROLE.get(c, "dim"))
                for c in gutter[:len(marks)]
            ]
            spans.append((gutter[len(marks):], "dim"))
        lines.append(([sp for sp in spans if sp[0]], kind, idx))

    for idx, (kind, g, s) in enumerate(items):
        if kind == "group" and idx > 0:
            lines.append(([], "gap", -1))
        starts[idx] = len(lines)
        if kind == "group":
            closed = (
                _rows.group_collapsed(g, collapsed, flt)
                or _rows.auto_collapsed(g, None, flt, raised)
            )
            # Expanded, the children carry their own marks.
            add_row(
                idx, kind, 0, ("▸" if closed else "▾", "dim"),
                (labels.get(g.cwd, g.cwd), "project"),
                f"  ({len(g.sessions)})",
                _goals.worst_mark(g.sessions) if closed else "",
            )
        elif kind in ("goal", "slice"):
            children_of, _ = tree(g)
            closed = _rows.goal_collapsed(s, flt) or _rows.auto_collapsed(
                g, s, flt, raised, children_of, members[idx]
            )
            level = 2 if kind == "slice" else 1
            if closed:
                marks = _goals.goal_rollup(g, s, members[idx])
            else:
                marks = core.STATUS["done"][0] if s.done else ""
            role = "dim" if s.done else "goal" if kind == "goal" else "text"
            count = len(members[idx])
            add_row(
                idx, kind, level, ("▸" if closed else "▾", "dim"),
                (s.name, role), f"  ({count})", marks,
            )
            if (
                count == 0
                and not closed
                and not _goals.goal_children(g, s, children_of)
            ):
                if id(g) not in empty_orders:
                    empty_orders[id(g)] = empty_goal_order(g, children_of)
                indent = " " * (core.INDENT * (level + 1))
                hint = core.truncate_cols(
                    indent + goal_hint(g, s, empty_orders[id(g)]), avail
                )
                lines.append(([(hint, "dim")], "hint", -1))
        elif kind in ("more", "goal_more", "slice_more"):
            spans = tier_spans(items[idx], max(2, avail))
            lines.append((spans, "more", idx))
        else:
            if id(g) not in depths:
                depths[id(g)] = session_depths(g, tree(g)[1])
            # Needs input is the one status waiting on the user, so its title
            # is coloured too; a done row is dim throughout.
            role = {"needs_input": "needs_input", "done": "dim"}.get(
                s.status, "text"
            )
            add_row(
                idx, kind, depths[id(g)].get(s.id, 0) + 1,
                (core.STATUS[s.status][0], s.status),
                (re.sub(r"\s+", " ", s.title), role),
                marks=core.HARNESS[s.harness]["glyph"],
            )
        heights[idx] = len(lines) - starts[idx]
    return lines, starts, heights


def build_lines(items, w, collapsed, flt, labels=None, trees=None):
    """`layout_lines()` with each line's spans joined into plain text."""
    lines, starts, heights = layout_lines(
        items, w, collapsed, flt, labels, trees
    )
    return (
        [("".join(t for t, _ in spans), kind, idx)
         for spans, kind, idx in lines],
        starts, heights,
    )


def draw(
    stdscr, groups, flt, cursor, offset, collapsed, message="", expanded=None,
    notice="", tier_action=None,
):
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    def put(y: int, text: str, attr: int, pad: bool = True) -> None:
        if not 0 <= y < h or w < 2:
            return
        text = (core.fit_cols if pad else core.truncate_cols)(text, w - 1)
        try:
            stdscr.addnstr(y, 0, text, len(text), attr)
        except curses.error:
            pass  # a tiny or mid-resize terminal must never kill the panel

    def put_spans(y: int, spans: list[Span], focus=None) -> None:
        x = 0
        for text, role in spans:
            action = role in ("hide", "show")
            width = w if action and w == 2 else w - 1
            text = core.truncate_cols(text, width - x)
            if not text:
                break
            attr = curses.A_REVERSE if role == focus else role_attr(role)
            try:
                stdscr.addnstr(y, x, text, len(text), attr)
            except curses.error:
                return  # as in put()
            end = x + core.display_width(text)
            if action:
                for col in range(x, end):
                    hits.actions[y, col] = role
            x = end

    title = f" Sassy Code — {sum(len(g.sessions) for g in groups)} sessions "
    put(0, title, curses.A_REVERSE | curses.A_BOLD)
    if flt:
        put(1, f" filter: {flt}", curses.A_DIM, pad=False)

    trees = {id(g): _goals.goal_tree(g) for g in groups}
    items = list(_rows.rows_for(groups, flt, collapsed, expanded, trees=trees))
    selected = highlighted_row(items, cursor)
    actions = _rows.tier_actions(selected)
    if actions and tier_action not in actions:
        tier_action = actions[0]
    keys = footer_lines(footer_items(selected, tier_action), w)
    if notice:
        keys = footer_lines([notice.strip()], w) + keys
    footer_h = len(keys)
    list_top = 2 if flt else 1
    avail = max(1, h - list_top - footer_h)
    if items:
        cursor = min(max(cursor, 0), len(items) - 1)
    else:
        cursor = 0

    lines, starts, heights = layout_lines(
        items, w, collapsed, flt, _rows.canonical_group_names(groups), trees
    )

    # Keep the whole selected item (which may span several lines) visible.
    if items:
        start = starts[cursor]
        end = start + heights[cursor]
        if start < offset:
            offset = start
        if end > offset + avail:
            offset = end - avail
    offset = max(0, min(offset, max(0, len(lines) - avail)))

    hits = HitMap()
    for i in range(avail):
        li = offset + i
        if li >= len(lines):
            break
        spans, kind, idx = lines[li]
        y = i + list_top
        if kind == "gap":
            hits[y] = None
            continue
        hits[y] = None if kind == "hint" else items[idx]
        if kind == "more":
            put_spans(y, spans, tier_action if idx == cursor else None)
        elif idx == cursor:
            # One solid bar: span colours would break it up.
            attr = curses.A_REVERSE
            if kind in ("group", "goal"):
                attr |= curses.A_BOLD
            put(y, "".join(t for t, _ in spans), attr)
        else:
            put_spans(y, spans)

    footer = footer_lines([message.strip()], w)[:footer_h] if message else keys
    for i in range(footer_h):
        text = footer[i] if i < len(footer) else ""
        put(h - footer_h + i, text,
            curses.A_REVERSE | (curses.A_BOLD if message else 0))
    try:
        stdscr.refresh()
    except curses.error:
        pass
    return cursor, offset, hits
