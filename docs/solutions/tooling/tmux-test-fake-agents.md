---
title: Wait for a fake agent to arm its trap, and give it an id no other run has
category: tooling
tags: [testing, tmux, flaky, process-table, signals]
created: 2027-01-01
---

## Problem

The reaped-agent reopen tests in `tests/test_background.py` failed now and then
on a busy machine, with `KeyError: 'slow-reap'` or a "running outside
sassy-code" refusal. They passed on an idle one.

## Root cause

Four fixture assumptions, none of them a panel bug:

- A process shows up in `ps` before its script has run a line. `kill-pane`'s
  HUP could reach the fake `pi` before it set the HUP trap that was meant to
  keep it alive, so it exited at once.
- The trap held the agent for at most 15 seconds of its own lifetime. Under
  load one test takes longer than that.
- The panel reads the machine-wide process table. Two test runs using the same
  literal session id each saw the other's fake agent as an outside writer.
- The panel drops a pending reopen after 10 seconds, and a loaded run could
  spend longer than that between Enter and the retry the test asserts.

## Solution

The fake agent writes `$HOME/armed` after setting its trap and `slow_reap()`
waits for that file. The 15-second cap is now 120: it only stops a leak, and
the test ends the hold by removing `$HOME/hold`. The session ids carry the test
process id (`SLOW`, `NEXT`, `SUCCESSOR`). `slow_reap()` holds
`panel.main.time.monotonic` still, so only the timeout test moves the deadline.

## Prevention

A test that depends on how a fake process handles a signal waits for the process
to say it is ready; finding its PID is not enough. A session id that reaches
`present_session()` or a process-table lookup should be unique to the run. Other
cases in the module still use literal ids such as `aaa`, so run one copy of the
module at a time.
