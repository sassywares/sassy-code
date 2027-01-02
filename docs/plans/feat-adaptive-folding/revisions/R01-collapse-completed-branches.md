---
artifact: revision
r: 1
date: 2027-01-02
generated_by: sassy-plan@0.19.16
status: applied
confirmed: true
supersedes: []
depends_on: []
phases: [P1]
commit: 1006cf5c791e7928436c40780f3e20424b681cc0
---

# R01 — Collapse completed branches

## Asked

> There are some things here that can be changed
>
> There is only one thing actually. So for example if a project has all of its sessions and goals and everything, everything inside the project marked as done, then right now if the project isn't manually collapsed, what we see is the project and then just the N more button and so instead of this we're kind of displaying or wasting away a line here. If a project or if for example if a session has everything within marked as done and that is the case then we just collapse the session. Similar rule applies to a goal. If a goal has everything within marked as done then we just collapse it and similar rule applies to a slice if everything within is marked as done we collapse it unless the user manually opens it. We collapse it and this way we save the user some lines and they can always manually open if they want and if they get an active session inside or an active slice inside or an active goal inside then of course that already gets compensated

## Items

- **R01.1 — amend · P1.** Automatically collapse projects, goals and slices with only done descendants to their heading rather than displaying a lone more row. Respect manual opening and distinguish automatic from manual collapse when work resumes.
  - Superseded in part: “D10: Keep project headings visible even when they have no adaptive items, with a more action when items are hidden (user-approved, over hiding the project).”
  - Related: “D17: Collapsing and reopening a container resets its tier to adaptive, preserving existing base-tier behavior (user-approved, over restoring the prior expanded level).”

## Interview

- **R01-Q1 — Confirm the all-done exception and manual opening behavior.** Recommend auto-collapse only for nonempty branches where every descendant is explicitly done, not merely idle. Keep it derived: when work returns, normal adaptive rules apply; explicit manual collapse still wins. Opening an auto-collapsed heading should reveal the first batch directly, not just a more row. This saves a click but makes an exception to D17 for automatic folds; returning to the adaptive base folds the all-done branch again. Alternative: open to the more row first, preserving the extra step.
  - Answer: “1” — user confirmed the amendment and chose “Show the first batch immediately” over opening to just the more row.

## Recorded

R01.1 applied in `1006cf5c791e7928436c40780f3e20424b681cc0`. D21 adds an exception to two decisions:

> D10: Keep project headings visible even when they have no adaptive items, with a more action when items are hidden (user-approved, over hiding the project).

> D17: Collapsing and reopening a container resets its tier to adaptive, preserving existing base-tier behavior (user-approved, over restoring the prior expanded level).

At adaptive, a visible project, goal or slice with nonempty, entirely done contents folds to its heading. Opening it shows the first batch immediately. Returning to adaptive folds it again. This does not persist a manual collapse or hide matching filter results. The commit updates row generation, rendering, controls, documentation and regression tests across all three levels.
