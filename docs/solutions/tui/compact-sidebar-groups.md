---
title: Keep one project's sessions from swallowing the sidebar
category: tui
tags: [curses, sidebar, layout, session-limit, paths]
created: 2026-10-24
updated: 2026-12-23
---

## Problem

The control panel rendered every session in the store. One busy project (71
sessions) pushed every other project below the fold, and project headings showed
long literal paths (`~/Documents/Workspace/Sassywares/tap2-workspace`), which
truncated at the panel width before the session count was readable. Adjacent
projects also ran together because headings and session rows looked alike.

## Root cause

There was no per-project display limit: `rows_for()` yielded all matching
sessions for every group. The heading used `shorten_cwd()`, which only replaced
the home prefix with `~`, so a project still competed with its own path for the
narrow panel's width. Layout emitted one line per item with no visual separator
between groups.

## Solution

- `rows_for(groups, flt, collapsed, expanded)` starts with the adaptive tier.
  `tier_cap()` budgets additional inactive siblings with
  `base * (2**level - 1)`: 0, 5, 15, 35… at project level. The project
  heading keeps the full session count: `▾ root  (22)`. A collapsed heading
  puts its worst descendant mark in the right-hand gutter; an expanded
  heading has no mark because its rows carry their own.
- `expanded` maps a container key to its tier level: a project cwd for a
  project `more` row, a goal id for a `goal_more` row, and a slice id for a
  `slice_more` row. Goal children page from `GOAL_SESSION_LIMIT` (3 → 9, 21…) and
  slice sessions from `SLICE_SESSION_LIMIT` (the same 3 → 9, 21…).
  `tier_up()` / `tier_down()` change one level, and level 0 drops the entry.
- Adaptive siblings stay in recency order without spending that budget:
  sessions in progress, needing input or in error, plus open goals and slices
  and any done node containing such a session. Use the resolved status, so a
  manual done mark still wins over an error. An open slice alone never makes
  its done parent visible.
- A `more` row carries `(hidden, can_hide)` (goal and slice rows prefix their
  node). In an expanded container it appears when something is hidden or
  the level is above zero.
  The first action is `show less` above zero, then `N more` if any are hidden.
- A lone count under a heading wastes a line when everything inside is done.
  `auto_collapsed()` checks all descendant nodes and sessions at adaptive,
  not just visible children: an idle session or open slice deep in a done
  branch still needs a way in. Empty containers stay as they were. Derive
  this on each draw rather than setting a collapse flag, so activity can
  bring the branch back.
- `[` and `]` are the universal pair and move exactly one level per press in
  both directions, on the container row, its `more` row, or a session row
  (which acts on its container): `]` expands a collapsed container at the base
  tier (first batch for all-done contents), then reveals one tier per
  press; `[` hides one tier above the base,
  then collapses the container at the base tier. `h`/`l` are aliases.
  Arrows work the same except on tier rows, where they choose the action
  that Enter activates. Clicking a label activates that action directly.
  A step from a tier row keeps it selected when possible. A reveal elsewhere
  lands on the first new row; hiding lands on the tier row or its container.
  Revealing when nothing is hidden is a no-op.
- The filter always shows every match, and a collapsed project shows only its
  heading, so neither state hides search results behind the limit.
- `canonical_group_names()` builds display labels from the *set* of cwds, not
  their order: home is `root`, a project is its folder name
  (`tap2-workspace`), and same-named folders grow parent components until they
  are unique (`a/app`, `b/app`). A folder literally named `root` cannot shadow
  home's label.
- `layout_lines()` inserts one empty `gap` line before every group after
  the first. `draw()` skips gap lines, and the cursor still indexes items, not
  lines.

`cursor_for_key()` falls back from a hidden session to its project's `more` row
before the heading, so a session that slips behind the limit keeps its
neighbourhood highlighted instead of jumping to the top.

## Prevention

`tests/test_selection.py` covers the limit, the `more`/`show less` label, live
sessions past the limit, filter and collapse interaction, canonical-name
uniqueness (including `root`), and the single gap between projects.
`tests/test_goals.py` covers tier boundaries and payloads, the
collapsed-project rollup, and
`tests/test_goal_lifecycle.py` drives the `[`/`]`/`h`/`l`/`Enter` dispatch
through `main_curses`. When adding a new row kind, handle it in `row_key()`,
`cursor_for_key()`, `layout_lines()` and `draw()` — the four places that switch
on `kind` — and in `set_tier()`, which owns the reveal/hide/collapse behaviour.
