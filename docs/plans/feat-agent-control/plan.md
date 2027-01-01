---
type: feat
status: active
created: 2027-01-01
updated: 2027-01-01
---

# Agent control surface

## Intent
Give any Pi or Claude Code session opened through the panel the ability to manage sassy-code's goals, slices and sessions, without modifying the user's own skills or harness config. It is delivered as a CLI over the existing headless mutations, one harness-agnostic skill that teaches the CLI, and launch-line injection of that skill per session, followed by an experiment pass.

## Decisions
- D1: The CLI is the single contract; skills and extensions are thin layers over it. (user-directed, over native-only harness extensions or an MCP server: one surface serves every harness that has a shell, and stdlib-only makes a server awkward)
- D2: The user's installed skills and harness config are never modified; the capability arrives from sassy-code itself at launch. (user-directed, over teaching each skill about sassy-code: an unrelated skill set, such as article-writing skills, must work unchanged)
- D3: Phase order is CLI, then skill, then launch injection, then experiments. (user-directed)
- D4: The CLI calls the existing headless backend; no mutation is reimplemented. `run_command` takes primitives and needs no App. (from code: `panel/actions.py:39`, `panel/goals.py:185-399`, `panel/parsers.py:456`)
- D5: The CLI does not nudge the panel. The panel re-reads state on its 2-second idle tick through mtime-and-size caches, so an outside write shows within about 2 seconds. (from code: `panel/main.py:92`, `panel/state.py:300`)
- D6: Concurrent writers are safe as-is: every store write re-reads, applies and replaces atomically. (from code: `panel/state.py:318-345`)

- D7: The first agent surface is the reversible set only: list the tree; create and rename goals and slices; move a session into a goal, a slice or back to loose; rename a session; mark done or reopen for goals, slices and sessions. (user-approved, over adding session spawning or the panel's full action set: every action can be undone from the panel, so a confused agent cannot lose work)
- D8: No reach limit. A command acts on the caller's own project by default, and on any other project when one is named explicitly; any session in the target project may be moved, renamed or marked, not only the caller. (user-directed, over refusing other projects or limiting an agent to its own session: an agent started in a parent folder such as Documents already sits above every project, and they are all the user's projects)
- D9: Goals and slices are addressed by name or by id. A slice is named together with its goal; an id is always accepted; every command prints the ids it touched. A name that matches nothing is refused with the available names listed and never creates one. (user-approved, over ids only or names only: names make a single command work without a lookup, ids survive a rename in a long-running flow)
- D10: With no session named, the CLI resolves the caller itself: first the session the calling tmux pane holds, through the existing resolver that follows in-process switches, then an id sassy-code exports into the session at launch. If neither answers, the command is refused and asks for an id; it never guesses. Another session is named by its id or a unique prefix, and an ambiguous prefix is refused with the matches listed. Titles never address a session. (user-approved, over always-explicit ids or addressing by title: the pane lookup stays correct after a Pi `/new` where an exported id goes stale, and titles are neither unique nor stable; resolver from code: `panel/panes.py:238`, first-match prefix lookup at `panel/panes.py:101` is too loose to reuse as-is)
- D11: The agent calls a `sassy-code` command. The `main` launcher learns subcommands (no arguments opens the panel as today, arguments run the CLI), and the launch line adds one small repo folder to the session's `PATH` holding a `sassy-code` executable that forwards to `main`. Nothing is written outside the repo. (user-approved, over an exported path variable or a one-time install into `~/.local/bin`: the `PATH` change lives only in sessions sassy-code launched; today there is no executable, only an alias to `main`, from code: `main:5-10`, `README.md` § install alias)
- D12: Commands are conventional subcommands, noun then verb: `sassy-code goal create …`, `sassy-code session move …`. The panel's `:` prompt is respelled to match, so `goal:create` becomes `goal create`, and the project keeps one vocabulary. Done and reopen are two separate verbs, never a toggle. (user-directed, over keeping the colon words in the CLI: a familiar CLI shape, with the prompt changed to follow it so there are not two spellings; current words from code: `panel/actions.py:39-97`)
- D13: The old colon spellings are dropped with no alias and no hint; `goal:create` becomes an ordinary `unknown command`. (user-directed, over a refusal that names the new form or a hidden alias: one spelling, nothing extra carried in the dispatcher)
- D14: Full parity: every CLI verb also works in the panel's `:` prompt, including `session move` and `done`/`reopen` for goals, slices and sessions. (user-directed, over keeping the prompt to its five respelled commands or adding only done and reopen: one grammar in both places, accepting the extra build and test work and the overlap with the `m` and `x` keys)
- D15: The grammar is the same in the CLI and the prompt; only the default target differs. In the prompt a command with no target named acts on the highlighted row, and an explicitly named goal, slice or session wins over the highlight. A highlighted row of the wrong kind is refused in the footer. (user-approved, over explicit names only: the five existing commands already act on the highlighted row, and losing that would be a step back for the panel)
- D16: Output contract. Plain one-line text by default; `--json` on any command prints a structured result with the ids it touched. `sassy-code list` shows the caller's project as a tree of goals, slices and sessions with status and ids, `--all` shows every project. A refusal exits non-zero with one line on standard error and changes nothing. Repeating a command that is already true (done on a done goal, reopen on an open one, a move to where the session already is) exits zero and says `no change`. (user-approved, over JSON by default or switching on whether a terminal is attached: the same command is typed by hand through the alias, and one command should print one thing everywhere)
- D17: Proactivity. When the work is visibly organised into parts (a goal with slices, a plan with phases), the agent mirrors it into sassy-code unprompted: it creates the goal and slices, files sessions under them and marks them done as they finish. For ordinary one-off work it acts only when the user asks. (user-approved, over acting only when asked or always filing every session: it delivers the goal-with-slices flow without prompting and leaves casual sessions alone; a wrong guess is undone from the panel, D7)
- D18: Injection is on by default for every session opened through the panel, and one environment variable set before starting sassy-code turns it off, launching plain sessions exactly as today. Injection is three launch-line additions that live only in that session: the skill, a one-line instruction carrying D17, and the `sassy-code` command on `PATH`. (user-approved, over opt-in or always-on with no switch: the surface is reversible-only, and the switch covers a user who wants the harness untouched or a harness version where a flag misbehaves)
- D19: In Claude Code, injected sessions pre-allow shell commands starting with `sassy-code` and nothing else, through a session-only launch-line setting; the user's own permission settings are not edited. If the experiment phase shows a launch-line setting does not merge with existing permissions as expected, the fallback is to leave permissions alone and document the one rule in the README. Pi does not prompt. (user-approved, over leaving permissions alone or pre-allowing only `list`: a background session would otherwise stall on a prompt nobody sees; the allowance covers only the reversible actions of D7 and is switched off with D18)
- D20: This plan ships no Pi extension. If the experiment phase finds the CLI names the wrong session after a Pi `/new` or `/resume`, the plan records it, the skill tells Pi agents to pass their session id explicitly after a switch, and the extension becomes its own plan. (user-approved, over building it here conditionally or regardless: keeps this plan bounded and harness-neutral, D1)
- D21: The feature is called "agent control" and is switched off with `SASSY_CODE_AGENT_CONTROL=0`. The glossary line saying harnesses never know about goals is reworded: goals stay stored by sassy-code alone, and a harness changes them only through agent control. (user-approved, over "agent access" or "remote control": it says what it is, and matches `SASSY_CODE_STATE_DIR` in style; line from code: `CONCEPTS.md:106-107`)
- D22: The CLI needs neither a running panel nor tmux for anything except working out the calling session: every change is a write to the state files or a transcript title line. (from code: `panel/goals.py`, `panel/state.py:345`, `panel/parsers.py:456`)
- D23: `session done` requires a named session; with none named it is refused with the reason. Goals and slices can be marked done by any caller, and `session reopen`, `session move` and `session rename` still default to the calling session. (user-approved, over allowing self-done as a last action or adding a grace window to done marks: newer activity in a session undoes its done mark, so a session that marks itself done and then writes its closing message reopens; from code: `panel/state.py:396-424`)
- D24: Documents change with the code, per the project's upkeep table: `README.md` (commands, the environment variable, files), `CONCEPTS.md` (the command line entry respelled, the agent control entry, the goal line of D21), `docs/architecture.md` (the CLI entry and launch injection), `AGENTS.md` (layout rows and the new rules), and `docs/solutions/` (the experiment findings, and the rename-prefill entry respelled). (from code: `AGENTS.md` § Docs upkeep)
- D25: Every QA row is `Manual`: the project has no dogfood recipe configured. (from code: `.sassywares/config.yaml` has no `dogfood` key)
- D26: Store writes hold an inter-process lock across read, apply and replace; this supersedes D6's "safe as-is". (R01)
- D27: The caller is confirmed or refused. Claude Code's live session record for the pane's process wins over the pane tag; any caller that is not visibly mid-turn, from the pane or the exported id, is refused, and an ambiguous successor is refused. The pane lookup follows Pi `/handoff`, `/fork` and `/clone` only, superseding D10's rationale about `/new`. The panel's own tracking after `/new`, `/resume` or `/clear` is unchanged here. (R02)
- D28: `list` is a command-line verb only, an exception to D14. (R03)
- D29: A Pi session in a project with its own `.pi/APPEND_SYSTEM.md` gets no one-line instruction, an exception to D18; an existing global file is passed ahead of the instruction. (R04)
- D30: Moving a session into a goal it only inherits writes explicit membership and reports `moved`, an exception to D16. (R05)
- D31: A goal, slice or `list` command with a calling session that cannot be confirmed and no `--project` is refused; with no calling session the current directory stays the default. (R06)
- D32: `sassy-code` is installed as a symlink to `main` on `PATH`, not a shell alias, so the injected shim's bare-call refusal holds; `main` gets no refusal of its own. (R07)

## Constraints
- Done marks keep their existing meaning; nothing in this plan changes how activity reopens a session. (D23)
- `panel/` stays stdlib-only, the import graph stays one-way, and harness differences stay data on `core.HARNESS`, not branches. (from code: `AGENTS.md` § Architecture rules, § Rules that must not break)
- The sassy skills, starcrew and any other installed skill are not edited by this plan. (D2)
- Commands must stay fast. Listing every project parses every transcript and takes about 7 seconds on this machine today (`python3 -m panel --list`, 482 lines), so goal and slice commands must not scan transcripts, and a session command must locate its one transcript without a full load. (measured 2027-01-01)
- The panel identifies a pane's harness and session from the process command line, so the injected flags and environment must not break that matching. (from code: `panel/procs.py:195`, `panel/procs.py:212`, `panel/panes.py:238`)
- In the prompt, unquoted trailing words still form the name, as today (`goal create API: v2 rewrite`), and `R` still prefills the rename command with a blank argument. (from code: `tests/test_goals.py:110`, `docs/solutions/tui/rename-prefill-and-blank-refusal.md`)
- Injection reaches a session only when the panel launches its process: a new session and every resume through the panel. A session started outside and adopted while running is not injected until it is next resumed through the panel. (from code: `panel/panes.py:72-99`, adoption at `panel/panes.py:346`)
- Nothing is written to the user's harness config (`~/.claude`, `~/.pi`) or to any installed skill. (D2, D18)
- A session started outside the panel has no `sassy-code` command and no injected skill. (D11)
- A move still stays inside one project; only the target project is selectable, never a cross-project move. (from code: `CONCEPTS.md` § Move, `panel/goals.py:257`)
- Non-goal: delete and trash, including the goal cascade, are not reachable from the agent surface. (D7)
- Non-goal: collapse and expand are view state and stay panel-only. (D7)

## Deferred
- F7: The panel following a session after `/new`, `/resume` or `/clear`, and Pi process lines carrying no session selector — a follow-up plan. (user-deferred, R02)
- F8: A proper install and update path for other users. (user-deferred, R07)
- F5: The repo folder names for the skill and the `PATH` shim, and the name of the variable carrying the session id into a launched session. (implementation-time)
- F6: The exact files Claude Code needs around a skill loaded by `--plugin-dir`, checked against its current documentation before writing them. (implementation-time)
- F4: How a session command finds one transcript by id without loading every project. (implementation-time)
- F3: A Pi extension reporting the true session id, and typed tools — its own plan, only if the identity check in the experiment phase fails. (user-deferred)
- F2: How a slice is spelled beside its goal, given a name may contain `/` (separate goal and slice arguments, or a separator) — settled with the command shape. (implementation-time)
- F1: Starting a new session from an agent, with a cap on panes — a follow-up plan once injection is proven. (user-deferred)

## Assumptions

## Phase tracking

| Phase | Goal | Status |
|-------|------|--------|
| P1 | One grammar in the `:` prompt | Done |
| P2 | The `sassy-code` CLI for goals, slices and listing | Done |
| P3 | Session commands and caller resolution | Done |
| P4 | The agent control skill | Done |
| P5 | Launch injection | Done |
| P6 | Experiments and fallbacks | Done |

Status values: `Pending` | `In progress` | `Blocked` | `Done` | `Withdrawn — R<nn>`

## Phases

### P1 — One grammar in the `:` prompt

**Goal:** The prompt's five commands are spelled noun then verb through one parser the CLI will share.

**Why this slice:** The respelling is user-visible on its own and gives every later phase a single dispatcher to extend.

**Review:** logic

**Work (vertical):**
- Backend: a shared command parser and dispatcher taking noun, verb, name words and options; `goal create`, `goal rename`, `slice create`, `slice rename`, `session rename` routed to the existing backend calls; the colon spellings removed (D12, D13).
- Frontend: the prompt and the `R` rename prefill use the new spelling; the highlighted row stays the default target (D15).
- Tests/config: the colon spellings in `tests/test_goals.py`, `tests/test_goal_lifecycle.py`, `tests/test_session_rename.py` and `tests/test_background.py` respelled; a case that an old spelling is `unknown command`.
- Docs: `README.md`, `CONCEPTS.md` and the rename-prefill solution entry respelled (D24).

**Done when:** Every existing prompt behaviour works under the new spelling, an old colon spelling reports `unknown command`, and the full test suite passes.

#### QA — P1 (Manual)

| ID | Check | Mode | Status | Notes |
|----|-------|------|--------|-------|
| P1-Q1 | In the panel, `:goal create Demo` makes a goal and lands the cursor on it | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P1-Q2 | `R` on a goal, a slice and a session opens the prompt with the new spelling and a blank name, and typing a name renames it | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P1-Q3 | `:goal:create Demo` shows `unknown command` in the footer and changes nothing | Manual | Done | Approved by the user at the gate, 2027-01-01 |

### P2 — The `sassy-code` CLI for goals, slices and listing

**Goal:** Goals and slices can be listed, created, renamed, marked done and reopened from a shell.

**Why this slice:** It proves the entry point, name resolution and the output contract end to end without touching sessions.

**Review:** logic

**Work (vertical):**
- Backend: `main` runs the CLI when given arguments and opens the panel otherwise (D11); `list` with `--all` and `--json` (D16); `goal` and `slice` `create`, `rename`, `done`, `reopen` addressed by name or id, with an explicit project option and the caller's project as default (D8, D9); explicit done and reopen built on the existing toggle so a repeat says `no change` (D12, D16); refusals exit non-zero on standard error.
- Frontend: `goal done`, `goal reopen`, `slice done`, `slice reopen` also work in the prompt on the highlighted row or a named target (D14, D15).
- Tests/config: a new CLI test module on an isolated state directory covering each command, name and id addressing, unknown names, repeats and `--json`; goal and slice commands proven not to read transcripts.
- Docs: `README.md` commands section and `CONCEPTS.md` (D24).

**Done when:** Each goal and slice command works by name and by id from a shell with no panel running, prints the ids it touched, is repeat-safe, and returns without scanning transcripts.

#### QA — P2 (Manual)

| ID | Check | Mode | Status | Notes |
|----|-------|------|--------|-------|
| P2-Q1 | With the panel open, run `sassy-code goal create "CLI demo"` in another terminal; the goal appears in the panel within a few seconds | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P2-Q2 | Create a slice under it by goal name, mark the slice done, run the same command again and see `no change`, then reopen it | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P2-Q3 | `sassy-code list` shows the current project's tree with ids, and `--all` shows every project | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P2-Q4 | A misspelled goal name is refused, lists the available names, and changes nothing | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P2-Q5 | A goal command returns in about a second | Manual | Done | Approved by the user at the gate, 2027-01-01 |

### P3 — Session commands and caller resolution

**Goal:** A session can be moved, renamed, marked done and reopened from a shell, with the calling session worked out automatically.

**Why this slice:** Session identity is the one hard part, so it gets its own phase and its own checks.

**Review:** logic

**Work (vertical):**
- Backend: `session move` (to a goal, a slice or loose), `session rename`, `session done`, `session reopen`; the caller resolved from the calling tmux pane through the existing resolver, then from the exported id, else refused (D10); another session by id or unique prefix, an ambiguous prefix refused with its matches (D10); `session done` refused when no session is named (D23); one transcript located by id without a full load.
- Frontend: the same four verbs in the prompt on the highlighted session or a named one (D14, D15).
- Tests/config: CLI tests for each verb, the resolution order, the refusals and cross-harness rename; prompt tests for the new verbs.
- Docs: `README.md` and `CONCEPTS.md` (D24).

**Done when:** From inside a session opened through the panel, a session command with no id acts on that session; outside tmux with no id it is refused; and a named session in any project can be moved, renamed, marked done and reopened.

#### QA — P3 (Manual)

| ID | Check | Mode | Status | Notes |
|----|-------|------|--------|-------|
| P3-Q1 | In a Claude Code session opened through the panel, run the launcher by its full path with `session move --goal "CLI demo"` and no session id; that session's row moves under the goal | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P3-Q2 | The same in a Pi session | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P3-Q3 | `session done` with no id is refused with the reason; with another session's id it marks that row done | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P3-Q4 | A prefix matching two sessions is refused and lists both | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P3-Q5 | In the panel, `:session move` with a goal named moves the highlighted session, and on a goal row it is refused in the footer | Manual | Done | Approved by the user at the gate, 2027-01-01 |

### P4 — The agent control skill

**Goal:** One harness-neutral skill teaches an agent the commands and when to use them.

**Why this slice:** The skill is the only thing an agent reads, so its wording is reviewed on its own before anything injects it.

**Review:** surface

**Work (vertical):**
- Skill: one `SKILL.md` in the repo, outside the project's own development skills, covering the commands, addressing by name or id, `--json` for ids, the proactivity rule (D17), the named-session rule for done (D23), and passing an explicit session id after a Pi in-process switch (D20).
- Docs: `AGENTS.md` layout row and `README.md` files section (D24).

**Done when:** The skill, loaded by hand into a Pi session and a Claude Code session, is enough for the agent to create a goal with slices and file sessions under them when asked.

#### QA — P4 (Manual)

| ID | Check | Mode | Status | Notes |
|----|-------|------|--------|-------|
| P4-Q1 | Start Claude Code by hand with the skill loaded and ask it to create a goal with two slices and file itself under one; the panel shows the result | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P4-Q2 | The same in Pi | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P4-Q3 | The skill reads correctly to you: nothing in it names a harness-specific step | Manual | Done | Approved by the user at the gate, 2027-01-01 |

### P5 — Launch injection

**Goal:** Every session the panel launches or resumes carries agent control, and one variable turns that off.

**Why this slice:** It is the delivery mechanism of D2: nothing of the user's is modified, and the capability exists only in launched sessions.

**Review:** logic

**Work (vertical):**
- Backend: injection described as data on each `core.HARNESS` entry and applied in the shared launch helpers for new and resumed sessions; the skill passed by each harness's own flag, the one-line instruction, the `PATH` folder with the `sassy-code` shim, the exported session id, and in Claude Code the session-only allowance for `sassy-code` (D11, D18, D19); `SASSY_CODE_AGENT_CONTROL=0` launches plain sessions (D21); process and pane matching unchanged.
- Tests/config: launch-line tests for both harnesses, new and resume, on and off; the existing process-matching and background tests still pass against the longer command lines.
- Docs: `README.md` (the feature and the variable), `docs/architecture.md`, `AGENTS.md` (the rule that injection is launch-line only and harness data), `CONCEPTS.md` agent control entry and the reworded goal line (D21, D24).

**Done when:** A new or resumed session in either harness has the skill and the `sassy-code` command without any file under `~/.claude` or `~/.pi` changing, the panel still tracks those panes correctly, and the variable restores today's launch lines exactly.

#### QA — P5 (Manual)

| ID | Check | Mode | Status | Notes |
|----|-------|------|--------|-------|
| P5-Q1 | Open a new Claude Code session through the panel and ask it to file itself under a goal; it does so without a permission prompt | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P5-Q2 | The same in a new Pi session | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P5-Q3 | Resume an older session of each harness through the panel and repeat | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P5-Q4 | Start sassy-code with `SASSY_CODE_AGENT_CONTROL=0`; a new session has no `sassy-code` command and no skill | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P5-Q5 | Status marks, swapping between sessions and background reaping behave as before with injection on | Manual | Done | Approved by the user at the gate, 2027-01-01 |

### P6 — Experiments and fallbacks

**Goal:** The open behaviours are checked in real sessions, recorded, and the agreed fallbacks applied where a check fails.

**Why this slice:** Several decisions rest on harness behaviour that was confirmed only from help text.

**Review:** surface

**Work (vertical):**
- Checks: each injection flag honoured on new and on resume in both harnesses; how the injected skill is named inside Claude Code; the session-only allowance merging with the user's own permissions (fallback D19); the caller resolved correctly after a Pi `/new` and `/resume` inside a pane (fallback D20); an unrelated skill doing structured work gets mirrored, and a casual session is left alone (D17); an outside write showing in the panel within a few seconds (D5).
- Fallbacks: a failed check applies its recorded fallback, or opens a revision when none was agreed.
- Docs: the findings as a `docs/solutions/` entry (D24).

**Done when:** Every check has a recorded result, each failure has its fallback applied or a revision opened, and the solutions entry is written.

#### QA — P6 (Manual)

| ID | Check | Mode | Status | Notes |
|----|-------|------|--------|-------|
| P6-Q1 | Run a structured workflow from an unmodified skill in an injected session; its parts appear as a goal with slices | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P6-Q2 | Do a small one-off task in an injected session; the agent leaves the panel alone | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P6-Q3 | In a Pi pane, run `/new`, then ask the agent to file itself; the new session is the one that moves | Manual | Done | Approved by the user at the gate, 2027-01-01 |
| P6-Q4 | The solutions entry matches what you saw | Manual | Done | Approved by the user at the gate, 2027-01-01 |

## Revisions

| R | Date | Class | Target | Summary | Status |
|---|------|-------|--------|---------|--------|
| R01 | 2027-01-01 | gap | P2 | Store lock; D6 corrected | applied |
| R02 | 2027-01-01 | mixed | P3 | Caller confirmed or refused; panel tracking deferred | applied |
| R03 | 2027-01-01 | amend | P2 | `list` is CLI-only | applied |
| R04 | 2027-01-01 | amend | P5 | No instruction for a Pi project append file | applied |
| R05 | 2027-01-01 | gap | P3 | Inherited move says `moved` | applied |
| R06 | 2027-01-01 | amend | P3 | Goal commands refuse an unconfirmed caller | applied |
| R07 | 2027-01-01 | amend | P5 | Symlink install replaces the alias | applied |
| R08 | 2027-01-01 | scope | plan | Stabilise the tmux background tests | applied |
