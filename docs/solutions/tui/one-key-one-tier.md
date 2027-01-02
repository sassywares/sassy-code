---
title: Give the tier step and the fold one key, and land on what the label says
category: tui
tags: [curses, tiers, collapse, more-row, keys]
created: 2026-11-21
---

## Problem

Expanding a long project or goal felt broken: `]` did nothing once the container
was already expanded, `[` collapsed the whole thing instead of hiding one tier,
and activating the `… show fewer` row was a no-op that left the list unchanged.
Users had to press `[` twice (or collapse and re-expand) to see the rows they
had just revealed.

## Root cause

Two independent axes of state were wired to separate actions:

- Tier level lived in `expanded` and could only be raised from a `more` row's
  activation.
- Collapse lived on the container (`collapsed` or `Goal.collapsed`) and `[`/`]`
  toggled that flag on a container or session row.

So on a container row, `]` only expanded (already expanded ⇒ nothing) and `[`
only collapsed (throwing away the visible tier). The `more` row had the
opposite gap: its activation always ran "reveal", even when its own label said
`… show fewer`, so the one row that could shrink the list could not.

## Solution

`App.set_tier()` (`panel.main`) treats both keys as one level per
press, on any row that owns a container:

- `show` (`]`/`l`/`→`): expand a collapsed container at the base tier (dropping
  any stored level); otherwise `tier_reveal()`. The exception is a nonempty
  heading with all descendants done: expanding by key or click goes straight
  to level 1, since level 0 would immediately collapse it again.
- `hide` (`[`/`h`/`←`): at a raised tier `tier_hide()`; at the base tier there
  is no tier left to hide, so collapse the container. An automatically
  collapsed heading is already collapsed; do not turn it into a manual
  collapse that would hide returning work.
- `toggle` (Enter/click): flip a container. On a tier row arrows choose
  instead of stepping. Enter activates the highlighted label and a click
  activates the label under the pointer (`more_click_action()` uses the
  drawn cells so padding is inert).

Two supporting rules make the single step feel right:

- `tier_reveal()` advances once if anything is hidden. Adaptive entries do
  not spend the inactive budget, so each step adds rows. Keep focus on the
  activated control when possible. From other rows, find the first new item
  by identity: it may sort before a previously visible session.
- With a filter active, `set_tier` refuses both keys. A filter ignores limits
  and expands everything, so mutating the tier there would change state the
  user cannot see; clearing the filter restores the stored tiers untouched.

## Prevention

`tests/test_goal_lifecycle.py` covers direct steps, action selection, Enter,
refresh, filter and collapse at every depth. `tests/test_mouse.py` checks
that even shortened labels activate independently and padding doesn't.
When adding a new row kind, route it through `set_tier` rather than
introducing a second collapse key.

## Related

The tier caps and `more` row rendering are described in
[`compact-sidebar-groups.md`](../tui/compact-sidebar-groups.md).
