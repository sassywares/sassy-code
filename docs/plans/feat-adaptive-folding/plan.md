---
type: feat
status: active
created: 2027-01-02
updated: 2027-01-02
---

# Adaptive folding

## Intent
Replace the fixed-count first tier with an adaptive view of active sessions and relevant goals and slices; retain stepped expansion and collapse, with adaptive as the lowest level.

## Decisions
- D1: Explore an adaptive lowest tier while retaining the existing stepped folding system (user-approved, over redesigning all tiers).
- D2: Show in-progress, needs-input, and errored sessions in the adaptive view; waiting work and errors need attention (user-approved, over in-progress alone, and subsequently over hiding errors).
- D3: Show open goals even without an active session; a goal being open represents ongoing work (user-approved, over showing goals only when they contain an active session).
- D4: Within an open goal, show open slices even without an active session; completed slices are tucked away unless they contain an active session (user-approved, over requiring an active session).
- D5: Expansion shows additional inactive items on top of adaptive items, using the existing cumulative caps (projects: 5, 15, 35…; goals and slices: 3, 9, 21…) (user-directed for additional items; user-approved for cumulative caps, over fixed-size batches).
- D6: A done goal with an open slice but no active session is tucked away; an active session keeps its branch visible (user-approved, over keeping the goal visible merely because its slice is open).
- D7: Preserve manually collapsed containers; make their row visible and show descendant status in the existing rollup rather than automatically expanding them (user-approved).
- D8: At expanded levels, offer show less before count-more on the same row; omit show less at the adaptive base (user-directed interaction; same row user-approved, over separate rows). On entering the row, select its first available action; left/right move the highlighted selection, and Enter or a mouse click activates the chosen action, like dialogue buttons (user-directed, superseding direct left/right activation).
- D9: Preserve existing tier shortcuts elsewhere: brackets change tiers and left/right retain their existing behavior except on the action row (user-approved).
- D10: Keep project headings visible even when they have no adaptive items, with a more action when items are hidden (user-approved, over hiding the project).
- D11: After activation or refresh, retain the selected action while available; otherwise select the remaining action, or use the existing selection fallback if the row disappears (user-approved, over resetting to the first action).
- D12: Preserve filtering behavior: filters ignore tiers and clearing a filter restores the prior tier (user-approved, over applying adaptive folding to results).
- D13: Recalculate adaptive membership on activity changes without resetting a user's expanded tier (user-approved, over returning automatically to adaptive).
- D14: Preserve existing recency ordering when inactive items are revealed, rather than grouping adaptive items first (user-approved).
- D15: On narrow panels, shorten action labels as needed while keeping the controls on one row, separately keyboard-selectable and clickable (user-approved, over wrapping).
- D16: When a done goal is visible because it contains an active session, show its open slices even when those slices have no active session (user-approved, over restricting its children to active-session paths).
- D17: Collapsing and reopening a container resets its tier to adaptive, preserving existing base-tier behavior (user-approved, over restoring the prior expanded level).
- D18: Preserve done status precedence: manually done sessions remain tucked away even if their last event was an error (user-approved, over showing done errors).
- D19: Verify adaptive rules, counts, keyboard selection and mouse hit targets with automated tests, plus a manual panel check for interaction and fit (user-approved).
- D20: Keep tiers in memory only; a fresh panel starts at adaptive (user-approved, over persisting expanded tiers).

- D21 (R01, exception to D10 and D17): At the adaptive base, automatically collapse a visible project, goal or slice with nonempty, entirely done contents to its heading instead of showing a lone more row. Every descendant must be marked done; idle is not done. Opening it immediately shows the first batch. Returning to the base folds it again. This is derived, not a manual collapse: when work returns, normal adaptive rules apply. Explicit manual collapse still wins and filters still show matches.

## Constraints
- Preserve existing project headings, explicit collapse behavior, filtering, recency ordering, status precedence and tier shortcuts outside the action row.
- Preserve in-progress visibility and container rollup invariants; never override a manual collapse.
- Out of scope: changing session status detection, goal or slice completion semantics, or their data storage (user-approved).
- Keep panel stdlib-only; update user-facing keys and interaction documentation along with the implementation.

## Deferred
- F1: Exact compact labels and internal selection representation — implementation-time, provided all agreed interaction and one-row requirements hold (user-approved).

## Assumptions

## Phase tracking

| Phase | Goal | Status |
|-------|------|--------|
| P1 | Adaptive panel | Done |

## Phases

### P1 — Adaptive panel

**Goal:** Deliver adaptive folding and the combined selectable expansion controls end to end.

**Why this slice:** Tiering, controls, rendering, and selection must work together in the live panel.

**Review:** logic

**Work (vertical):**
- Compute adaptive membership at project, goal and slice levels, including descendant attention and open container rules, without persisting tiers.
- Apply existing cumulative caps to inactive items only, retaining sorting, filtering, refresh and manual collapse behavior.
- Render compact, independently selectable and clickable show-less and more actions on one row; handle navigation, activation, focus continuity and narrow widths.
- Update relevant README, architecture, keymap/help and invariant documentation; add unit and interaction regressions.

**Done when:** All recorded decisions work across project, goal and slice levels, including live changes, filtering, collapse, keyboard and mouse interaction; relevant automated tests pass.

#### QA — P1

| ID | Check | Mode | Status | Notes |
|----|-------|------|--------|-------|
| P1-Q1 | In the panel, exercise active and inactive work, both action controls, tier changes, and narrow width; confirm the interaction and fit match the decisions. | Manual | Done | User approved code and manual QA after R01: “everything approved, ship this”. |

## Revisions

| R | Date | Class | Target | Summary | Status |
|---|------|-------|--------|---------|--------|
| R01 | 2027-01-02 | amend | P1 | Collapse all-done branches and open directly to the first batch | applied |
