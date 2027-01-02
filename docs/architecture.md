# Architecture

How sassy-code works. Vocabulary: [`CONCEPTS.md`](../CONCEPTS.md). Rules:
[`AGENTS.md`](../AGENTS.md). Reasons: [`docs/solutions/`](solutions/).

## Process model

`main` is a bash launcher. In the dedicated `sassy-code` tmux session it creates
the session (or a new window when it has no live panel), splits horizontally
with `-b -l $WIDTH` so the **control panel** is the narrow left pane and the
**session viewer** the wide right one, tags the panel pane
`@sassy_panel=<start time>`, and sends it `PANEL_CMD --target <viewer pane id>`.
Only the panel pane is killed when the panel exits; any non-zero exit except 130
(Ctrl-C, a normal way out) prints `sassy-code: panel exited with status N. Press
Enter to close.` and waits for Enter. `q` only detaches. `main` follows
symlinks to find its checkout, so the installed `sassy-code` link works.

`PANEL_CMD` is `cd "$DIR" && env PYTHONPATH="$DIR"
SASSY_CODE_AGENT_CONTROL=<value> python3 -m panel`. The `cd`
is load-bearing: `python3 -m` puts the caller's cwd on `sys.path` ahead of
`PYTHONPATH`, so a project with its own `panel/` package would be imported. The
panel always runs with the repo as its cwd and never reads it; every spawned
session gets an explicit cwd. `ensure_tmux_config` disables the repeatable
default prefix+arrow bindings and binds a free prefix key (default `N`) to
`--new-session --pane #{pane_id}`, never overwriting a user binding. There is
no harness API and no server: one stdlib `curses` process reads session files,
asks tmux for pane state, and runs tmux commands.

## Command line

Given any argument, `main` skips the layout and runs
`python3 -m panel cli <caller cwd> <args>`, with the same `cd "$DIR"` guard; the
caller's physical cwd travels as an argument and is the default project when no
calling session is found. A caller found but unconfirmed
(`identity.UnconfirmedCaller`) is not that case: without `--project`,
`cli.default_project()` refuses rather than use the cwd.
`panel.cli` prints what one command did. `panel.commands` holds the grammar and
the one dispatcher it shares with the `:` prompt: names and ids are resolved
there, and `done`/`reopen` set a value inside a single store write
(`goals.set_goal_done`, `state.set_session_done`) so a repeat writes nothing.
Goal and slice commands read `goals.json`; `list` calls `load_groups()`, which
parses every transcript even for one project, because a session's project comes
from its file. Nothing nudges the panel: its 2 s refresh sees the changed store.

A session command never loads every project (`panel.identity`). Each harness
names a transcript after its session id, captured by
`core.HARNESS[h]["file_id"]`, so `session_matches()` finds an id or a prefix by
listing the two stores, and only the match is parsed. A file whose name does not
carry its id is not addressable here.

`identity.caller_session()` answers who is calling. With `$TMUX_PANE` set it
reads that pane from `layout_panes()` and the process table. A harness whose
`core.HARNESS` entry has a `registry` (Claude Code) is asked first: the record
for the pane agent's pid names the session it holds now
(`procs.registry_record`), which the tag and command line do not after `/clear`
or `/resume`. Without a record it loads the sessions the tag and command line
name and hands them to `pane_live_session()`, so the answer matches the panel's.
For a harness with a `parent` header field (Pi) it also loads the successors:
only the headers beside the named transcript are read, as a switch keeps the
process's directory. A pane with no agent left, or a command-line prefix that
matches several ids, gives no answer, and the id in `SASSY_CODE_SESSION` is
used. An empty process snapshot is unknown, so the tag answers.

An answer is then confirmed or refused (`UnconfirmedCaller`): the session must
be mid-turn (`status.pending_turn`), a named session still mid-turn must not
have been passed over for a successor, and the transcript's id must be the one
asked for. A command typed from an idle agent pane is therefore refused without
`--session`. `session done` never asks for the caller. The caller's project is
also the default project of goal, slice and `list` commands; an unconfirmed
caller refuses them unless `--project` is given.

## Launch injection

New and resumed sessions pass through `panes._agent_control()`, which adds agent
control to the launch line and nothing to any config file. What differs per
harness is the `inject` entry on `core.HARNESS`:

| Key | Holds |
|---|---|
| `skill` | the arguments that load the skill; `{agent}` is the repo's `agent/` |
| `prompt_flag` | the flag that appends `core.AGENT_INSTRUCTION` |
| `allow` | arguments pre-approving the `sassy-code` command (Claude Code) |
| `prompt_file` | the user's appended-prompt file that `prompt_flag` would replace (Pi) |

The line is `/usr/bin/env PATH=<agent/bin>:"$PATH" SASSY_CODE_SESSION=<id>
<plain command> <arguments>`. `env` sets the variables, not shell syntax, so a
csh or tcsh login shell runs the line; the Pi profile shim's own `env` prefix is
extended, not nested. `$PATH` expands in the pane's shell. `env` execs the agent,
so the agent's `ps` line holds no assignments, and the arguments follow the
session selector, so the first selector in it is the real one.

Only the exact value `SASSY_CODE_AGENT_CONTROL=0` in the panel's environment
returns the plain command unchanged. A tmux pane does not inherit the launching
shell's environment, so `main` always writes the variable into the panel command,
empty when unset: a server started under `0` cannot keep control off.

Claude Code records the system prompt, appended text included, on a
conversation's first request and resends that record on resume until compaction
(`--system-prompt-snapshot`, on by default; the launch line leaves it alone). A
resumed session therefore keeps the prompt it began with: without the instruction
if it began without agent control, with it if it began with control on, whatever
the current launch passes. The skill, `PATH` and allowance follow the current
launch.

For a `prompt_file` harness, a project file means the flag is not passed (the
file loads only in a trusted project, which the panel cannot tell); otherwise an
existing global file is passed ahead of the instruction. A set `home_env`
(`PI_CODING_AGENT_DIR`) is also written to the launch line, so the agent uses the
directory the panel looked in rather than the tmux server's.
`agent/bin/sassy-code` runs the checkout's `main`. `agent/.claude-plugin/plugin.json`
names the Claude Code plugin, so its skill is `sassy-code:sassy-code`.

## Panes, tags and liveness

A **managed pane** (the viewer or a background pane) carries
`@sassy_session=<session id>`, which travels with the pane through swaps and
panel restarts and is the authoritative identity. The panel finds its own pane
from `$TMUX_PANE` and re-derives the viewer slot from its window after every
swap, because pane ids travel with processes; no pane id is cached.

Identity is not liveness: a tag survives the agent process, so a pane whose `pi`
or `claude` exited is a leftover shell still carrying it. Liveness needs a
descendant agent process (`pane_is_live`, `pane_has_agent`), except that an
empty process snapshot is *unknown*, not dead, and falls back to the tag-only
answer — one failed `ps` must not flip every live session to idle or reap
hidden panes.

Pane liveness and external-session checks share `procs._agent_program()`
through `command_harness()` and `presentation_session_id()`.
It checks the executable after an optional `env` prefix, or the script run by
a shell, Node, Bun or Deno. It skips known interpreter options and their
operands, not shell `-c` or JavaScript eval text. The Claude Code npm package
hint applies only to the JavaScript entry point. `ps` can lose argument
boundaries, so path recovery is best effort: the Pi profile shim repeats its
state directory, and a split directory can continue in executable or script
position, but `bin/pi` after `/bin/echo` is a separate argument.

An in-process switch (`/handoff`, `/fork`, `/clone`) replaces the Pi session
inside the same process, so the tag and command line keep naming the old
session. The panel follows the successor in the new file's `parentSession`
header, re-tags the pane, and moves the **in progress** marker to it.
`pane_switch_target()` resolves the live session from the tag *and* the command
line, because a handoff from a handoff can make the successor a sibling rather
than a child. Claude transcripts have no session-level parent link, so each
resumed Claude session is its own identity.

`Enter` (or a double-click) presents a session: it adopts an existing tagged
pane (the one in the viewer wins when there are several), or starts
`pi --session <id>` / `claude --resume <id>` in a hidden single-pane window of
`sassy-code-bg`, then swaps it into the viewer with `swap-pane -dZ`. The
displaced process keeps its scrollback, cwd and in-flight turn; nothing is
respawned or killed to switch, and a session already running outside managed
panes is refused rather than duplicated. For this refusal only,
`external_writer_pids()` checks the target harness and its own session options
before `--`. `presentation_session_id()` trusts a non-persistence flag only
before possible prompt text. `-p` itself does not end options. Since `ps`
flattens arguments, `pi -p summarize --session abc-123` could be a prompt or
a real selector; the guard keeps the match rather than risk a second writer.
An exact ID wins over longer Pi IDs sharing its prefix. Without an exact ID,
a Pi prefix must be unique in the current list. If a later session makes it
ambiguous, the snapshot cannot recover the original choice, so neither row
is protected by that prefix. Status, reaping and deletion use the shared
program check, not the presentation-only selector rules.

A Pi whose process line carries no session selector cannot be identified by its
command line, so deleting its live managed session is refused, a handoff from a
handoff is not followed and a copy running outside the panel is not detected
(see [the live checks](solutions/tooling/agent-control-live-checks.md#pis-process-line-is-just-pi)).

Harness selection and each new (`--session-id`) or resumed (`--session`) Pi
process share `panes._pi_shim()`. It checks `~/.sassywares/pi-profiles/bin/pi`
then `~/.pi/profiles-bin/pi`. A nonempty `PI_PROFILES_STATE_DIR` replaces both
with its own `bin/pi` (absolute or `~/` roots only). Launch uses the quoted
absolute path of the first executable file or bare `pi` if none qualifies.
`panes._pi_invoke()` sets the selected absolute state root or unsets the
variable for default lookups on the shim process, not the tmux session.
Only the shim decides which account to use, from the environment and the
project cwd passed to tmux.

## Modules

`panel/__init__.py` re-exports every non-app module for reads; it never imports
`panel.main`, because a package `__init__` that imports its `__main__` module
makes `python3 -m panel` execute it twice. App-layer names live in `main.py`,
reached as `panel.main.<name>`.

| Module | Lines | Contents |
|---|---|---|
| `__init__.py` | 42 | Facade: wildcard re-exports of every non-app module, plus a few leading-underscore names tests read. Reads only. |
| `__main__.py` | 3 | `from panel.main import main; raise SystemExit(main())`. |
| `main.py` | 787 | `App` (`setup`, `run`, `dispatch_key`, `refresh`, `draw`, `teardown`, `set_tier`), `main_curses`/`_main_curses` (the curses wrapper seam and event loop), `list_lines`, `main()` and its argparse. |
| `core.py` | 393 | Constants (stores, state filenames, limits, columns, `STATUS`, `HARNESS`, mouse masks, `MOVE_*`, `REAP_GRACE`, `LEGACY_STATE_FILE`), the five dataclasses, time/text/width helpers, `rel_time`, `_infer_status`, and in-memory attention (`mark_attention`, `clear_attention`, `attention_active`). |
| `keymap.py` | 223 | The one binding table (`Row(scope, keys, action, footer, menu, also, listed)`, `ROWS`), `scope_for_row`, `footer_for_scope`, `footer_items`, `menu_rows`, `listed_rows`. `also` holds a hidden alias and a `menu=False`/`listed=False` row stays wired. |
| `parsers.py` | 554 | Claude transcript helpers and task-run tracking, `parse_pi_session`, `parse_claude_session`, `parse_session`, and `write_title` (the native title append a rename writes). |
| `procs.py` | 397 | `process_table`, `descendants`, command detection, `presentation_session_id`, `running_session_processes`, `is_server_command`, `working_claude_sessions` (Claude's live registry). |
| `state.py` | 542 | `STATE_DIR`, the legacy state-file migration, read/write `current`, and the JSON stores (`goals.json`, `sessions.json`, `trash/index.json`) with validation, atomic writes, mtime+size caches, corrupt-file guards and done marks. |
| `goals.py` | 752 | Goal records and loading, `parentSession` inheritance, create/rename/done/delete/move/filing, tree queries and rollup, hints, `new_session_plan`, `new_box_goal_action`, `new_box_sections`, `should_open_new_box`, and delete/restore snapshots of goal membership. |
| `tmuxctl.py` | 239 | Pure tmux plumbing: `tmux()`, pane queries, `layout_panes`, `managed_panes`, `viewer_pane_id`, `panel_pane_for`, tags, swap, focus, `send_reload`, `_spawn_bg_window`. No policy, no liveness decision. |
| `panes.py` | 550 | Harness data and spawn helpers, session index/switch, `external_writer_pids`, liveness (`pane_has_agent`, `pane_is_live`, `pane_switch_target`), adoption, `visible_layout`, `refresh_hidden`, `reap_hidden`, `reload_managed_panes`. |
| `identity.py` | 185 | `session_matches`/`read_match` (one transcript by id or prefix) and `caller_session` (pane, then `SASSY_CODE_SESSION`). |
| `status.py` | 188 | `pending_turn`, `session_status`, `session_files`/`read_session` with the parse cache, `load_groups`. |
| `trash.py` | 729 | The delete preflight (`busy_reason`), the `SIGTERM`-only stop, trash load/prune/purge, `delete_session`, the `delete_subtree` cascade transaction, `restore_entry`, pane cleanup and the picker filter. |
| `rows.py` | 552 | Recency, `canonical_group_names`, the tier map and limits, `GoalPlan`/`plan_goal`, `rows_for`, `row_key`. |
| `mouse.py` | 245 | `mouse_kind`, `click_kind`, drag/press/release helpers, `wheel_notch`, `more_click_action`, `cursor_for_key`, `mouse_debug`. |
| `view.py` | 500 | `footer_items` (delegating to `keymap`), `footer_lines`, `hit_test`, `goal_hint`, `session_depths`, `follow_viewer_switch`, `highlighted_row`, `role_attr`, `fit_row`, `layout_lines`, `build_lines`, `draw`. |
| `help.py` | 182 | The `?` keys menu: `help_lines`, `help_box_key`, `help_mouse_pick` and `help_box`, drawn through `boxes.run_picker`; long actions wrap onto non-selectable continuation lines. |
| `boxes.py` | 942 | `run_picker` (with an optional pinned footer), the new-session box, the Move-to box and the project-grouped Trash box with its aligned rows and key handlers. |
| `actions.py` | 533 | `present_session`, `PendingPresentation`, `new_session`, `detach_panel`, `apply_command` (the `:` prompt's side of `commands`), `prompt_line`, and every goal/session row action, including delete/restore/purge. |
| `commands.py` | 573 | The noun-verb grammar (`parse_command`, `split_line`, `split_argv`), name/id resolution, `Context`, `Result` and `execute`, the one dispatcher. |
| `cli.py` | 293 | The shell side: `run`, the text and `--json` output, and `list`. |

Import direction, bottom-up; no cycles, nothing imports upward:
`core` and `keymap` import nothing internal; `parsers`, `procs`, `tmuxctl` and
`state` import only `core`; `panes` adds `tmuxctl` and `procs`; `goals` adds
`state`; `status` adds `panes`,
`tmuxctl`, `parsers`, `procs`, `state` and `goals`; `identity` adds `panes`,
`procs`, `status` and `tmuxctl`; `commands` adds `goals`, `identity`, `parsers`,
`state` and `status`; `trash` adds `status`; `rows` adds `goals`; `view` adds
`keymap`; `mouse`, `boxes`, `help` and `actions` may import any of them (`boxes`
and `actions` call `trash`, never the reverse; `boxes` calls `actions`, never
the reverse; `boxes` and `help` call `keymap` for their rendered rows);
`actions` calls `commands`; `cli` imports `commands`, `goals`, `identity`,
`rows`, `state` and `status`, and only `main` imports it;
`main` may import any module, and `__main__.py` is the only module that imports
`main`. `cli` and `main` are the app layer, outside the facade.

## Data flow

`status.load_groups()` is the entry point for a refresh:

1. `parsers.parse_session` reads each session file into a `Session` (id, cwd,
   title, harness, timestamps, last role/stop reason, token counts, Claude
   bookkeeping), cached by path, mtime and size because Claude transcripts are
   large and the refresh runs every two seconds. Timestamps are UTC epochs,
   rendered only at draw time. A rename appends one native title line with
   `parsers.write_title`; the line type, field and whether it extends an entry
   tree come from `core.HARNESS[harness]["title"]`. Pi title entries link to
   the last persisted transcript entry, with guarded publication against
   concurrent or incomplete writes; Claude titles remain plain metadata
   appends. A title is not a message, so a live or mid-turn session may be
   renamed; the size change invalidates the parse cache and the next refresh
   reads the new title. There is no local title copy.
2. `procs.process_table()` and `panes` resolve live panes;
   `status.session_status()` merges the file-derived base with the live process,
   the done mark and attention; `load_groups()` sorts sessions into `Group`s by
   working directory and attaches goal membership.
3. `rows.rows_for()` turns groups and goals into the visible row tree with
   collapse state and tier limits; `view.draw()` paints it and returns a
   screen-line → row/item hit map that `hit_test()` consults, so the mouse is
   tested against what is actually on screen.
4. `main.App` runs the loop: dispatch a key or mouse event, or rebuild and
   redraw on the 2 s refresh tick.

Status precedence is `done > error > in progress > needs input > idle`. `done`
is the `x` mark in `sessions.json` and outranks every other status, so an
errored session the user has filed away stays filed away. The parsers set
`last_error` only when the latest turn message is a Pi assistant stop with
`stopReason=error` or a Claude Code assistant API failure (`isApiErrorMessage`
or `error`). A new prompt clears the failure. Pi's `aborted` ends the turn
without a failure. A failed tool result alone is not a session error.
`pending_turn()` treats a tool result as pending unless Claude Code has an
unanswered `AskUserQuestion`.

`in progress` is a live process with an unresolved turn
(`pending_turn()` reads only the turn) or a Claude Code session with work still
running (`busy`) and no unanswered `AskUserQuestion`; `needs input` is any other
live process (its turn is terminal or has not started, or a Claude
`AskUserQuestion` is unanswered) or an attention mark on a finished hidden
session; `idle` is neither live nor marked. `is_complete()` is the other question, for reaping only: false while background work or queued input
is outstanding (`open_tasks`, `queued_input`) or the session is `busy`.
`sassy-code list` run from a Pi agent's own pane reports that agent as `idle`,
because `tmuxctl.managed_panes()` leaves out the calling pane (`TMUX_PANE`) and
the process line carries no id.

`busy` comes from `procs.working_claude_sessions()`, which reads the
`sessions/<pid>.json` registry beside Claude's `projects` store on every refresh
and ignores a file whose pid is no longer a Claude process. Claude reports `busy`
for its turn and for background agents, and `shell` when only background shells
are left. A shell counts as work (tests, a build) unless every one left is a
recognised dev server or watcher: `is_server_command()` judges the command Claude
ran, read from the process table, and anything unrecognised is work. A listening
port is not the test, because a UI test run may start its own server. A
verified working process also counts as live when its command line names no
session id.

## Tiers

At level 0 (adaptive), `rows_for()` keeps every project heading.
`plan_goal()` propagates session activity up the tree before collapse:
`in_progress`, `needs_input` and `error` count, never `idle` or `done`.
`tier_page()` keeps those sessions, all open nodes and any done node holding
such a session. An open slice does not itself qualify a done parent; once
the parent is visible, the same rule applies to its children. Collapse still
wins: the heading shows the worst descendant (`✗` > `●` > `◐`, plus `✓` for a
done node) in its gutter. A collapsed project has the same rollup without age.

`tier_cap(base, L) = base * (2**L - 1)` budgets **only inactive siblings**
in existing done-last recency order. Projects count loose sessions and goals
together (`SESSION_LIMIT`: 0, 5, 15, 35…); goals count sessions and slices
together (`GOAL_SESSION_LIMIT`: 0, 3, 9, 21…); slices count sessions
(`SLICE_SESSION_LIMIT`: 0, 3, 9, 21…). `App.expanded` stores positive levels
by project cwd or node id, in memory only. Activity changes do not reset them.
Filters expand matches, skip tiers and disable tier stepping.

At adaptive, `rows.auto_collapsed()` hides the children and tier row of a
nonempty project, goal or slice when **all descendants** are done. The
heading's own done mark is irrelevant. An idle session or an open slice
even under a done goal prevents this. No collapse flag changes; activity
restores normal adaptive visibility unless the user explicitly collapsed it.
`]` reveals one tier or expands a collapsed heading; `[` hides one or collapses
at adaptive. Expansion normally returns to adaptive, except that expanding
a heading with all contents done goes straight to level 1. Returning to
level 0 collapses it again, leaving the heading selected.
A reveal from a heading or session lands on the first new row by identity:
it can sort ahead of an adaptive item.

A tier row ends in `(hidden, can_hide)`, with a node prepended below projects.
It offers show less above level zero, then count-more if siblings are hidden,
and disappears if neither applies. `App.tier_focus` pairs an action with its
stable row key. Entry chooses the first action; activation and refresh keep
the same action when available, else choose the remaining one. A disappearing
row uses the usual cursor fallback. Arrows choose on this row; Enter or a
click activates. Brackets and their letter aliases still step directly.

## Rows

`layout_lines()` turns every item into one line of `(text, role)` spans and
`draw()` paints each role through `role_attr()`; `build_lines()` is the same
layout as plain text. The mark sits at `INDENT` columns per level and the name
two after it. `fit_row()` shrinks a row: the name truncates to four columns, then
the count, the age and the gutter mark go, except that a rollup outlives the
name. The highlight is a single reverse bar except on tier rows: only the
chosen label is reversed. `tier_spans()` shortens both labels on one line.

## Mouse

`main_curses()` enables `curses.ALL_MOUSE_EVENTS` and restores the previous mask
on exit; the keyboard path never depends on it. `draw()` returns the screen-line
→ row/item map that `hit_test()` consults (`None` for a hint, gap or off-panel
line). `HitMap.actions` records the painted cells of each tier label;
`more_click_action()` ignores the gaps. `mouse_kind()` classifies an event
as a wheel notch, press, release or click. A second click on the same session
row inside `DOUBLE_CLICK_SECONDS`
(0.4 s) presents; a drag left press survives the refresh tick until its press is
older than `DRAG_EXPIRE_SECONDS` (30 s), a non-mouse key, or a box opens.

One notch moves exactly one row: a terminal may report one notch as a press and
a click, or as a prolonged event, so `wheel_notch()` debounces a same-direction
event inside `WHEEL_DEBOUNCE_SECONDS` (0.05 s), while a direction change is
always fresh. `mouse_kind()` reads only the real `BUTTON4_*` and `BUTTON5_*`
masks: wheel-up works everywhere, wheel-down is best-effort because macOS's
system ncurses has four buttons and drops a wheel-down notch inside the library.
`SASSY_CODE_MOUSE_DEBUG=<path>` logs one classification line per event; unset,
it is inert. The `n` and `m` boxes route mouse events through the same
`run_picker()`, where a click on an item picks and a click outside cancels.

## State files

Panel state lives in `~/.sassywares/sassy-code/`: `current` holds the presented
session id, so a restart re-presents it. `SASSY_CODE_STATE_DIR` moves the whole
directory, which is how the README screenshot runs a demo store in a temp dir.

- `goals.json` — `{"version": 1, "projects": {<cwd>: [goal, ...]}, "loose":
  {<cwd>: [session_id, ...]}}`. A goal's optional `parent` that is missing or
  unknown means top-level, so old files load unchanged. The `loose` map records
  explicit loose membership and may be missing.
- `sessions.json` — `{"version": 1, "sessions": {<id>: {"done": true,
  "done_at": <epoch>}}}`; activity newer than `done_at` revives a session
  without a write.
- `trash/index.json` — `{"version": 1, "entries": [entry, ...]}`, one entry per
  deleted session: `session_id`, `harness`, `title`, `original_path`,
  `trashed_path`, `cwd`, `goal_id`, `loose`, `done`, `deleted_at`. Transcripts
  live under `trash/files/`; a collision gets a timestamped name. Entries older
  than seven days are pruned on start.

All stores are cached by mtime and size and written atomically: re-read, write
a temp file in the state dir, rename. One exclusive `flock` on `.lock` in the
state dir spans the three steps, so concurrent processes (the panel and any
number of command lines) never lose each other's writes. A missing file means no goals, no done
marks or no trash; a corrupt or wrong-shape file hides that data, refuses
edits, warns in the footer and is never overwritten. The old
`~/.sassy-code-current` migrates in once on start, and the new file wins if
both exist. Attention marks are in memory only and lost on restart.

## Delete and trash

`D` on a session runs one preflight before anything moves. The transcript must
be readable and show no unresolved turn (`pending_turn()`), no running work
(`busy`), open background task or queued input, and the process snapshot must not be empty. An agent in
the session's managed panes is safe; an agent running under another session id
or outside managed panes refuses as external. The predicate and the stop live in
`panel.trash`, and the goal/slice cascade reuses both: it preflights every
explicit and inherited session in the subtree, and one unsafe member refuses the
whole delete before anything moves. A managed agent gets `SIGTERM` and up to three
seconds; a timeout refuses with nothing deleted, and the panel never sends
`SIGKILL` or signals a shell or tmux.

After the stop, the transcript moves to `trash/files/`, the manifest entry is
written, and the session's done record and explicit goal/loose membership are
removed. If writing `current` or a store fails after the move, the transcript
moves back and the records are rolled back. A presented session leaves its pane
alive as a shell and clears the pane's `@sassy_session` tag; a hidden background
pane is killed and dropped from the reap state. On success the highlight goes to
the row that took the deleted row's place: the row below, else the row above,
else the project heading. The neighbour is taken from the rows as drawn, so a
filter or a tier is honored, and a tier row (`more`, `goal_more`, `slice_more`)
is skipped because deleting a session lowers the hidden count and that row may
not be drawn next time.

`delete_subtree()` is the container cascade, one transaction over
`goal_subtree_members()`. It re-derives the member set from a fresh
`goals.json` parse before the first move, so a session another writer moved out
of the subtree is left alone and recorded entries match what is actually moved.
Every manifest entry is computed before the first transcript moves, so a store
read cannot fail halfway. It stops the whole subtree first, then moves every
transcript, then rewrites the trash index, the done marks and the goal records;
each store write is atomic and happens once. A stop failure aborts before any
move and leaves already-stopped sessions stopped. A move or write failure after
the first file moved rolls every transcript back, drops the entries whose files
returned, restores the done marks and leaves the goal records unchanged. When a
transcript cannot be moved back, the footer says so and that file stays in the
trash (indexed whenever the index is writable) instead of disappearing. On
success it selects the parent goal (for a slice) or the project heading.

`t` opens the Trash picker. Entries are grouped by project, deterministically
ordered by project name and newest first inside a group, with a non-selectable
project header line starting each group and a `PICKER_DIVIDER` rule between
groups (never above the first header and none in the empty or empty-filter
states). Each row is one aligned display line with title, harness and
right-aligned age columns; the title takes the width the dropped project column
freed and is truncated with `…` first, so the harness and age survive a narrow
panel. The box pins an action line read from the keymap's `Trash entry` rows
(`⏎ restore  d purge`) below a separator rule: the panel footer behind a modal
box is stale and may be covered, so the box owns its own visible actions. Neither
the header nor the rule nor the hints are selectable or pickable. `Enter` restores: the
transcript moves back to its original path, the done record returns, and
`file_session_on_restore()` files it in its recorded goal or slice, reopening
and expanding that container. A missing container leaves the session loose. If
the original path is occupied or the trash copy is missing, restore refuses and
leaves the entry alone. `d` then `y` purges the entry and transcript for good;
purge also runs automatically for entries older than seven days at startup.

## Reaping

Only hidden panes are reaped, and only when the session is finished for real;
visible panes are never auto-reaped, and switching away never force-reaps from a
file read alone. Six independent gates:

- the latest assistant message carries a terminal stop reason (Pi `stop`,
  `error`, `aborted`; Claude `end_turn`, `stop_sequence`, `max_tokens`,
  `refusal`);
- that turn lasted the full `REAP_GRACE` (2 s), so a file that lags the process
  cannot kill a just-switched-away turn;
- Claude Code has no work running (`Session.busy`, above);
- no open background work: Claude Code launches and `SendMessage` resumes,
  closed by a matching `<task-notification>` or `TaskStop` result, including the
  "No task found with ID" error form — interim notifications close nothing;
- no input enqueued and not yet dequeued, removed or answered;
- no descendant agent process (a leftover shell, removed regardless); a run that
  only ever got an interim notification stays open until that check.

A hidden pane that completed its turn sets the in-memory attention mark, which
keeps its row on needs input after the pane is gone until the session is
presented or starts a new turn. Attention never keeps a process alive.

`reap_hidden` requires a process snapshot to kill a pane. On a successful
completed-pane kill it remembers each descendant agent's PID and the session
identity from the tag. A Pi handoff can leave argv naming the parent, and
command text can change during shutdown. `stopping_agents` forgets a PID only
when it is absent from a nonempty snapshot. This is panel-local memory, not
managed ownership: deletion checks are unchanged.

Before spawning, `present_session` refuses any matching outside PID not in
that set, even if another copy is exiting. A matching shutdown (by argv or
tag) or an unknown snapshot returns a `PendingPresentation` instead.
`App.refresh` retries through the same presentation path for up to 10 seconds,
using fresh sessions and panes. Input cancels the request, as does a changed
highlight or viewer tag, a missing session, or loss of panel focus or attachment.
`present_session` checks the viewer tag and panel focus after resolving the
retry's fresh layout, before presenting anything. No pane ID is saved.

`q`, Ctrl-C and Ctrl-C in the delete prompt call `detach_panel()`, which runs
`tmux detach-client` for the panel's session and nothing else: panel, viewer and
agents keep running, so `sassy-code` reattaches to the same state. Outside tmux
there is no client, so they exit the panel instead.
