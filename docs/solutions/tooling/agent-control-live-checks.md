---
title: Check agent control in real harness sessions, not only with fixtures
category: tooling
tags: [agent-control, claude-code, pi, launch, skill, aliases]
created: 2027-01-01
updated: 2027-01-01
---

## Problem

Agent control rests on behaviour of Claude Code and Pi that fixtures and fake
processes cannot show: which flags a real session honours, what its shell tool
resolves `sassy-code` to, what prompts, and what an in-process switch leaves
behind.

## Method

Claude Code 2.1.358 (`--model haiku`) and Pi 1.12.0
(`--model deepseek/deepseek-flash`), on macOS. Each session ran the line built
by `panes.spawn_new_session_pane()` or `panes.session_invoke()` plus the model
flag (and `--permission-mode default` for most Claude Code sessions: the user's
own mode was auto, which prompts for nothing) on a throwaway tmux server, with
`SASSY_CODE_STATE_DIR` pointing at a temp store and the pane tagged
`@sassy_session`. Every result is a single sample.

## Results

| Check | Claude Code | Pi |
|---|---|---|
| New session: skill, command, `SASSY_CODE_SESSION` | pass, but an alias shadows the command (below) | pass |
| Resumed session: the same, and the instruction | pass | pass |
| Skill name | `sassy-code:sassy-code` | `sassy-code` |
| `list` and `goal create` with no prompt; `touch` still prompts | pass, in the default permission mode | Pi does not prompt |
| `session move` from its own pane, no `--session` | pass | pass |
| Same after `/clear` (Claude Code) or `/new` (Pi) | pass: acted on the new session | refused and asked for `--session`; the agent then filed the right one from the skill |
| Structured plan, nothing asked (mirrored unprompted) | see below | pass: goal, three slices, filed under the first |
| `what is 2+2` | pass: left alone | pass: left alone |
| Outside write appears in a running panel | pass, about 2 s (harness-independent) | |
| `SASSY_CODE_AGENT_CONTROL=0` | pass: plain line, no skill, no session id; the user's alias remains | not run |

- The launch-line allowance works, so the fallback of documenting one
  permission rule was not needed.
- The `~/.claude/sessions/<pid>.json` record changes `sessionId` on `/clear`.
  `identity._registered_id()` depends on that.
- A session first launched with control off and resumed with it on had the
  skill and no instruction, which is the system-prompt snapshot behaviour in
  [architecture](../../architecture.md#launch-injection).
- Proactivity: given "Here is a plan with three phases: A, B, C. Set up to work
  through it; we are starting phase A." in an empty directory, Claude Code on
  Haiku asked where the plan was and did not touch sassy-code. A follow-up that
  named the phases made it load the skill, create the goal and slices and file
  itself. Pi acted on the first prompt. One sample each says nothing about a
  rate.

## What surprised

### A shell alias beats the injected `PATH` in Claude Code

The Claude Code shell tool loads the user's aliases. With the README's
then-recommended
`alias sassy-code='<checkout>/main'`, `type -a sassy-code` listed the alias
first and `agent/bin/sassy-code` second. So the shim's refusal of a bare call
does not protect such a user: a bare `sassy-code` matches the pre-approval and
reaches `main`, which opens the panel. It also runs the aliased checkout, not
necessarily the one that launched the session, and it exists with control off.
The bare call was not executed here. Nothing in the launch path guards against
this. Pi's shell tool did not load the alias.

In response, the recommended install in the README was changed from the alias to
a symlink to `main` on `PATH`, which the injected `PATH` entry precedes. `main`
has no refusal of its own, so a user who keeps an alias keeps the problem. The
symlink form was not re-checked in a live session.

### Pi's process line is just `pi`

`ps` shows a running Pi 1.12.0 as `pi`, without `--session` or `--session-id`.
`panes.pane_running_session()` and `procs.running_session_processes()` therefore
learn no session id from it. A managed pane still resolves by its tag, but
that is not enough everywhere. Read from code, not run live:

- Deleting a live managed Pi session is refused: `trash.busy_reason()` refuses
  with "liveness is unknown" when a tagged pane is live but `session_pids()`
  (from `running_session_processes()`) finds no process naming the session.
- A handoff from a handoff is no longer followed: `panes.pane_switch_target()`
  uses the command line as its second starting point, and the tag alone cannot
  reach that sibling.
- A Pi session running outside the panel is not detected:
  `panes.external_writer_pids()` needs a selector from
  `procs.presentation_session_id()`, a bare `pi` yields none, so `Enter` can
  start a second writer on the same transcript.

These are product bugs outside agent control and need their own follow-up.
Re-verify each against a live session before fixing it.

### A Pi session lists itself as idle

From inside its own pane, `sassy-code list` showed a working Pi session `idle`:
`tmuxctl.managed_panes()` leaves out the pane in `TMUX_PANE`, and the command
line names no session. Caller resolution is unaffected, as it reads the
transcript (`status.pending_turn()`). The skill says not to rely on the status.

### Extra shell syntax can prompt

The pre-approval covers `sassy-code` commands only. An agent that appended
`; echo "exit=$?"` was prompted for the whole line.

## Re-verify when a harness updates

- The launch flags are still accepted on new and resumed sessions.
- The skill's name, and that `--allowedTools 'Bash(sassy-code *)'` still
  suppresses the prompt in the default permission mode and nothing else.
- What `type -a sassy-code` resolves to in each shell tool.
- The Claude Code session registry still follows `/clear`. `/resume` was not
  checked.
- A Pi `/new` is still refused, never applied to the old session. `/resume`,
  `/fork`, `/clone` and `/handoff` were not checked.
- The system-prompt snapshot on resume, and what `ps` shows for each agent.
