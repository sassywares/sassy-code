# Sassy Code

**A lean, fast tmux control panel for Pi and Claude Code sessions — switch sessions without losing work.**

Sassy Code gives you a two-pane cockpit: a fast session list on the left and the
live agent session on the right. Switching keeps in-flight work alive in
background tmux panes. Sessions from both harnesses share one list, grouped by
working directory and marked with a small glyph: `π` for Pi, `✳` for Claude Code.

<img width="1440" height="890" alt="Sassy Code's two-pane cockpit: the session list on the left, the highlighted Pi session on the right" src="assets/sassy-code.svg" />

*Drawn from a demo store by `.agents/skills/sassy-code-shot/`: six projects,
both harnesses, every status mark. It renders a fixture, never your own
sessions, and is refreshed whenever a release is cut, so it shows the panel as
the tagged version looks.*

Every row is a mark and a name, two columns deeper per level, so the goals,
slices and sessions at one level line up. Titles truncate to one line with an
ellipsis; the harness glyph and the age sit in their own columns on the right.
Colour means status: only the mark is coloured, plus the title of a session that
needs input; done rows, counts, glyphs and ages are dim. Projects
are labelled with the folder's own name — `root` for home, `tap2-workspace`
rather than the whole path — with a blank line between them.

Every project starts at the **adaptive tier**. It shows sessions in progress,
needing input or in error, plus open goals and the open slices in each visible
goal. Done goals and slices appear at this tier only when a session in their
subtree needs attention; an open slice alone doesn't bring back a done goal.
Idle and done sessions stay tucked away. A collapsed container stays closed
and shows its worst descendant mark (`✗` > `●` > `◐`) on the right.

Even a project with nothing to show keeps its heading. `… N more` counts hidden
items directly inside the container. Each step reveals more of those items in
the usual recency order, without charging adaptive items against the limit:
5, 15, 35… per project (loose sessions and goals), 3, 9, 21… per goal (direct
sessions and slices) or slice (sessions). Refresh updates membership without
changing your tier. Tiers are in memory only; a fresh panel starts at adaptive.

At adaptive, a nonempty project, goal or slice with **every descendant marked
done** collapses to its heading instead of showing a lone `N more` row. An
idle session or an open goal or slice inside it prevents this. Expand the
heading with Enter, `]` or a click to see the first batch immediately (5 for a
project, 3 for a goal or slice). Return to adaptive to collapse it again.
This automatic collapse clears when work returns; a manual collapse stays
in place. Other headings expand at adaptive.

## Table of contents

- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Keys](#keys)
- [Mouse](#mouse)
- [Command line](#command-line)
- [Agent control](#agent-control)
- [Install the command](#install-the-command)
- [How it works](#how-it-works)
  - [Background lifecycle](#background-lifecycle)
- [Data source](#data-source)
- [Files](#files)

## Requirements

| Tool | Why it is needed | Install |
|---|---|---|
| [tmux](https://github.com/tmux/tmux/wiki/Installing) | creates the two panes and keeps background sessions alive | `brew install tmux` / `sudo apt install tmux` / [other platforms](https://github.com/tmux/tmux/wiki/Installing) |
| [Python 3](https://www.python.org/downloads/) | runs `panel/` (standard library only) | `brew install python` / `sudo apt install python3` / [python.org](https://python.org/downloads/) |
| [Pi](https://pi.dev) and/or [Claude Code](https://claude.com/claude-code) | the sessions this panel manages | `curl -fsSL https://pi.dev/install.sh \| sh` / `npm install -g @anthropic-ai/claude-code` |
| bash | runs the `main` launcher | preinstalled on macOS and most Linux distributions |

At least one harness must be installed; the panel shows an empty list for a store
it cannot find. Runs on macOS and Linux (including WSL), and needs no Python
packages beyond the standard library.

Pi needs no profile setup. For a new or resumed Pi session in a fresh pane,
the panel looks for an executable account router at
`~/.sassywares/pi-profiles/bin/pi`, then the legacy `~/.pi/profiles-bin/pi`,
even if neither is on `PATH`.

To use a different directory, set `PI_PROFILES_STATE_DIR` to an absolute path
or a path starting with `~/`, without colons or `..` components. A nonempty
override replaces both lookups with `<directory>/bin/pi`; an empty value
keeps the defaults. The panel sets the expanded override or clears a stale
tmux value for the shim command only. If the override is
invalid or no executable shim is found, the panel runs bare `pi` on `PATH`.
It never retries a failed shim with another Pi or changes a running session's
account.

## Quick start

Clone the repo and run the launcher:

```bash
git clone https://github.com/sassywares/sassy-code.git
cd sassy-code
./main
```

If the file is not executable, run `chmod +x main` or `bash main`.

- Run outside tmux: creates the dedicated `sassy-code` session and attaches.
  Its status line shows the whole session name before the window list; the
  launcher widens tmux's `status-left-length`, which would otherwise clip it.
- Run inside tmux: switches your client to `sassy-code`, creating it first when
  missing. Your current window is never split, and running it again inside
  `sassy-code` does not add a second panel. A session left without a live panel
  (after a crash, say) is rebuilt by adding a window; the old window and any
  agent in it are kept. The launcher marks the panel pane before it starts, so
  two quick launches still give one panel.
- `SASSY_CODE_WIDTH=25% ./main` overrides the left pane width (default `22%`).
- `SASSY_CODE_NEW_KEY=C-n ./main` chooses the prefix key for new sessions
  (default `N`; a key that is already bound is never taken).
- `SASSY_CODE_NEW_HARNESS=claude ./main` makes `n` start Claude Code when the
  highlighted project has no session to infer a harness from; otherwise the
  panel picks whichever harness is installed.
- `SASSY_CODE_AGENT_CONTROL=0 ./main` launches plain sessions, without
  [agent control](#agent-control). Only the exact value `0` turns it off.
- `SASSY_CODE_MOUSE_DEBUG=/tmp/sassywares/scratch/mouse.log ./main` appends one
  line per mouse event (`bstate` in hex, x, y, and how it was classified), for
  pinning an unknown wheel bit. Unset, it writes nothing.
- `SASSY_CODE_TMUX_CONFIG_ONLY=1 ./main` applies the tmux options and key
  bindings and exits, without building the layout or starting the panel.
- `PI_CODING_AGENT_SESSION_DIR` points the panel at a non-default Pi session
  store. For Claude Code, `SASSY_CODE_CLAUDE_SESSION_DIR` is the `projects`
  directory itself; `CLAUDE_CONFIG_DIR` is the config directory, and the panel
  appends `projects` to it.
- `SASSY_CODE_STATE_DIR` moves the panel's own state (goals, done marks, the
  presented session and the trash) off `~/.sassywares/sassy-code`, and
  `SASSY_CODE_PROCS_FIXTURE=<path>` replaces the live `ps` snapshot with a file
  in the same format. Together they let the README screenshot run a demo store
  in a temp directory: the first keeps it out of your state, the second is what
  makes `● in progress` show up without a real agent running.

## Keys

Every binding is one row of `panel/keymap.py`; the entity footers, the `?`
keys menu and this table read the same rows. A footer shows only what the
highlighted project, session, goal or slice can do, so no global hint leaks
into it. `?` adds the global, tmux and mouse bindings that no footer carries. The
box keys are in the table but not in the menu. On an empty list the footer
reads `↑/↓ move  ? keys`; a done session, goal or slice shows `x undo`. On a
tier row, the footer shows what Enter will do: `⏎ more` or `⏎ less`.

Some aliases keep working without appearing in the table or the menu: `j`/`k`
move the highlight, `g`/`G` (and `Home`/`End`) jump to the first or last row,
and `h`/`l` work like `[`/`]`.

`r` sends `/reload` to every managed pane still running Pi, whatever row is
highlighted; Claude Code has no equivalent.

| Scope | Keys | Action |
|---|---|---|
| List | ↑ ↓ | move the highlight |
| List | [ ] | step tiers or collapse/expand; ← → choose on a tier row |
| List | / | filter sessions, goals and slices |
| List | : | open the command line |
| List | r | reload every managed Pi session's skills; Claude Code has no equivalent |
| List | q | detach the panel; sessions keep running |
| List | Ctrl-C | detach the panel |
| No row | ↑ ↓ | move the highlight |
| No row | ? | open the keys menu |
| Project | ⏎ | collapse or expand the project |
| Project | n | start a session in the project |
| Session | ⏎ | present the session |
| Session | R | rename the session |
| Session | m | move the session to a goal or slice |
| Session | x | mark the session done, or undo it |
| Session | D | delete the session to the trash |
| Session | n | start a session in this session's project |
| Goal/slice | ⏎ | collapse or expand the goal or slice |
| Goal/slice | n | start a session in the goal or slice |
| Goal/slice | R | rename the goal or slice |
| Goal/slice | x | mark the goal or slice done, or undo it |
| Goal/slice | D | delete the goal or slice and its sessions to the trash |
| More/less | ← → | choose show less or more |
| More/less | ⏎ | activate the highlighted tier action |
| Trash | t | open the trash |
| Delete prompt | y | confirm the delete; any other key cancels |
| New box | ↑ ↓ | move between the Goal item and the harnesses |
| New box | Tab | switch between the Goal item and the harnesses |
| New box | 1–9 ⏎ | pick a harness or the Goal item |
| New box | Esc q Ctrl-C | close the box |
| Move box | ↑ ↓ | move the highlight |
| Move box | 1–9 ⏎ | pick a target |
| Move box | Esc q Ctrl-C | close the box |
| Trash box | ↑ ↓ | move the highlight |
| Trash box | / | filter by title, project or harness |
| Trash entry | ⏎ | restore the selected session |
| Trash entry | d y | purge the selected session after confirmation |
| Trash box | Esc q Ctrl-C | close the box |
| Keys menu | ↑ ↓ | scroll the menu |
| Keys menu | g G | jump to the top or bottom |
| Keys menu | ? Esc q Ctrl-C | close the menu |
| Tmux | prefix + N | start a session in the project under the highlight |
| Tmux | prefix + ← → ↑ ↓ | switch panes |
| Tmux | tmux kill-session -t sassy-code | end the panel, viewer and hidden sessions |
| Mouse | click | select a session or toggle a project, goal or slice |
| Mouse | click a tier action | show less or reveal the next tier |
| Mouse | double-click | present a session |
| Mouse | wheel | move the highlight one row |
| Mouse | drag a session | move it to a goal, slice or heading in the same project |
| Mouse | click in a box | pick an item; a click outside cancels |
| Mouse | Shift-drag | select terminal text; the terminal handles it |

`]` reveals one tier, or expands a collapsed container. `[` hides one tier,
then collapses at adaptive. On a session these keys act on its container.
Filtering shows all matches regardless of collapse or tier; the tier keys do
nothing until you clear the filter and return to your previous tiers.

`←`/`→` work like the brackets except on a tier row. There, they **choose**
between `show less` and `N more`; press Enter to activate. Only available
actions appear, always on one line (down to `-` and `+` in tight spaces).
Entering the row selects the first action. After a step or refresh the same
action stays selected if possible, otherwise the remaining one takes focus.

`n` starts a new session in the selected project, opening one boxed picker with
no section headings: the contextual `+ New goal` item on a project heading or
loose session, `+ New slice` on a goal row or a session inside one (a slice row
offers none), then one line per installed harness (`π Pi`, `✳ Claude Code`),
preselected on the inferred harness, with the `+` in the harness index column.
The box's keys are in the table above; `↑` from the first harness returns to
the contextual item. A harness item starts at once, loose or inside the
highlighted container; the Goal item asks for a harness and a name, creates the
container, and starts inside it. Project and goal rows always open the box; a
slice row only with more than one harness, and session rows and `prefix + N`
skip it and use the inferred harness.

`m` on a session opens the **Move to** box: `⌂ Top level` (loose) first,
`+ New goal` second, then a divider rule, then every goal of that project with
its slices as a tree (`├` a sibling, `└` the last child). A marker column holds
one glyph: `⌂` on `Top level` and `✓` on the container the session is in now
(never a done mark); words start in the name column, and a slice's connector
sits there too, so names never shift. Done goals and slices are dimmed.
A done target reopens and expands, and a running session keeps running. On any
other row `m` shows a footer warning.

`R` on a session, goal or slice opens the `:` line with `session rename`,
`goal rename` or `slice rename` and an empty argument; the current name is
never carried over, so type the fresh one. A blank or whitespace-only name
refuses without changing anything.
The rename appends the harness's own title line — `session_info` for Pi,
`custom-title` for Claude — so the panel and a resumed session show the same
name; there is no separate local copy. You can rename a live session, and the
row updates on the next refresh. A Pi rename links the title to the last
saved branch. A running Pi can continue from its own branch without going
through the title; reopening still shows the name and conversation. If Pi
writes during a rename, retry after the turn finishes. If the error says
`title written`, check the name first.

`/` filters (auto-expanding groups, goals and slices; it also matches the
harness name and goal/slice names), and `x` marks a session done (`✓`, dimmed
and sunk below active rows; `x` again revives it). `:goal create <name>` makes
an empty top-level goal in the highlighted row's project, and
`:slice create <name>` makes a slice under the highlighted goal (or under a
highlighted slice's parent); both refuse empty or case-insensitive duplicate
names under the same parent. `:session rename <name>` (or `R` on a session)
writes the harness title; an empty or whitespace-only name refuses.

`:goal done`, `:goal reopen`, `:slice done` and `:slice reopen` act on the
highlighted goal or slice, and `:session move`, `:session rename`,
`:session done` and `:session reopen` on the highlighted session; a row of
another kind is refused in the footer. The `:` line also takes the
[command line](#command-line)'s `--goal`, `--slice`, `--loose`, `--session` and
`--project` options, anywhere among the words (`:goal done --goal "Auth v2"`,
`:session move --goal "Auth v2"`); a named target wins over the highlight. Any
other word starting with `--` is refused unless it follows a bare `--`, and
`list`, `--json` and `--all` work only from a shell.

`D` on a session asks `Delete session '<title>'? y/n` in the footer. Deleting is
soft: the transcript moves to the trash and can be restored. It refuses, naming
the reason, while a turn or background work is unresolved, while the transcript
is unreadable, while the agent runs outside managed panes, or when the process
snapshot is unavailable. A managed agent is stopped with `SIGTERM` and a short
wait; a timeout refuses and nothing is moved. A presented session leaves its
pane as a plain shell, with the pane tag and `current` cleared; a hidden pane is
removed. The highlight lands where the deleted row stood: on the row below, else
the row above, else the project heading. A tier row is never picked (it can
disappear when the hidden count drops), and the neighbour comes only from the
rows as drawn, so a filter or a tier is honored.

`t` opens **Trash** as a project-grouped list: a bold project header starts
each group, with a divider rule between groups (never before the first) so each
project reads as its own block without a wasted blank line, then one row per
entry with aligned title, harness and age columns, newest first inside each
project and projects in a stable name order. A long
title is truncated with `…` so it never pushes the harness or age off a narrow
panel, and the age is right-aligned. Below a separator rule the box's own action
line reads `⏎ restore  d purge`, driven by the keymap rather than a hard-coded
hint and wrapped to the panel width. The `/` filter narrows by title, project or
harness; `Enter` restores and closes, and `d` purges for good and keeps the box
open. Restoring puts the transcript back at its original path,
restores its done mark and re-files it in its goal or slice; if that container
no longer exists, the session comes back loose. Trash entries and their
transcripts are purged automatically after seven days.

On a goal or slice row the footer lists only that row's actions: `Enter`
toggles it, `n` starts a session inside it, `R` opens the `:` line with
`goal rename` or `slice rename` and an empty argument, `x` marks it done
(collapsed, sunk below active siblings; `x` again reopens it, though all-done
contents still collapse at adaptive), and `D`
asks `Delete goal '<name>' and N sessions? y/n` or `Delete slice '<name>' and N
sessions? y/n` in the footer (the clause is dropped at zero); only `y` deletes.
Deleting a goal or slice cascades through every explicit and inherited session in
its subtree, done or not: each transcript moves to the trash, then the container
records go. It is all-or-nothing: if any member is busy, external or unknown, the
whole delete refuses and names it before anything moves, and a failed move or
record write moves every transcript back. Restore a member with `t`; its
container is gone, so it comes back loose in the project with its done mark. With
an unreadable `goals.json`, `sessions.json` or trash the action refuses with a
footer warning before the prompt. Done session marks live in
`~/.sassywares/sassy-code/sessions.json`, keyed by session id; an unreadable
file hides them and refuses edits without being overwritten. New activity or `x`
revives. `--list` nests slices under goals and shows done rows with `✓`.

A Pi `/handoff`, `/fork` or `/clone` from a goal or slice session stays in that
container when it lands in the same project. Known limits: a fork into another
working directory stays loose, a lineage passing through another directory
breaks, and a session started with Pi `/new` or Claude Code `/clear` inside a
goal session has no link to it and lands loose; start new phases with `n` /
`prefix + N`. Moves stay inside one project, containers cannot be moved, and a
moved-out Pi session's successors stay loose. The highlight follows the session,
not the row, as activity re-sorts the list.

From anywhere in the window, `prefix + N` asks the panel to run its own `n`
action in the project under the highlight without moving focus, so the keyboard
stays in the viewer (it sends the internal key `N`, skipping the new-session
box). The shortcut is installed only when that key is free;
`SASSY_CODE_NEW_KEY` chooses another. Switch back to the panel with your tmux
prefix + arrow. The launcher removes repeat from tmux's default repeatable
prefix+arrow `select-pane` bindings so the next arrow reaches the panel;
bindings with a different command are left alone, and a user binding
byte-identical to tmux's default is indistinguishable and will be normalized.

## Mouse

The panel turns on terminal mouse reporting while it runs; a terminal without
mouse support simply gets no mouse events, and the keyboard path is unchanged.

- A second click on the same session row within about 0.4 seconds presents it;
  a slower click only selects it.
- Click `N more` to reveal one tier or `show less` to hide one. The space
  between them does nothing.
- Scrolling moves the highlight one row per notch, and duplicate events from one
  notch are debounced. Wheel-up works on every Python/curses build; wheel-down
  needs 5-button support (`BUTTON5_*`), and the macOS system ncurses has only
  four buttons, so wheel-down is inert there — best-effort, never emulated.
- Pressing on a session row and releasing on a goal or slice in the same project
  moves the session there; releasing on that project's heading makes it loose.
  While the button is down the footer reads `moving <title>…`. Releasing
  anywhere else — another session, a hint line, the gap between projects, or
  another project — cancels the move.
- A click on the divider in the `n` box does nothing, and a click outside a box
  cancels it.

Hold `Shift` while dragging to select terminal text as usual: the terminal
handles `Shift`-drag itself, so the panel never sees it. Without `Shift`, a drag
that starts on a session row is a move.

## Command line

Goals, slices and sessions can also be managed from a shell. `main` with no arguments
opens the panel; with arguments it runs one command and exits, needing neither a
running panel nor tmux. With [`sassy-code` installed](#install-the-command):

```sh
sassy-code list                                   # this directory's project
sassy-code list --all                             # every project
sassy-code goal create Auth rewrite
sassy-code goal rename --goal "Auth rewrite" Auth v2
sassy-code goal done --goal "Auth v2"
sassy-code goal reopen --goal "Auth v2"
sassy-code slice create --goal "Auth v2" Tokens
sassy-code slice rename --goal "Auth v2" --slice Tokens Sessions
sassy-code slice done --goal "Auth v2" --slice Sessions
sassy-code slice reopen --goal "Auth v2" --slice Sessions
sassy-code session move --goal "Auth v2"          # the calling session
sassy-code session move --goal "Auth v2" --slice Sessions
sassy-code session move --loose
sassy-code session rename Token refresh
sassy-code session done --session 0199aaaa        # always needs --session
sassy-code session reopen --session 0199aaaa
```

A command is a noun, a verb and the new name, with options anywhere among the
words. `--goal` and
`--slice` take a name (any case) or an id; a slice is named beside its goal, or
by `--slice <id>` alone. The project is `--project <path>` when given, else the
calling session's, else, when there is no calling session (as in an ordinary
terminal), the directory you run it in. A calling session that cannot be
confirmed (see [session commands](#session-commands)) makes a goal, slice or
`list` command refuse and ask for `--project`; `list --all` is not affected. An
id is also found in other projects when `--project` is not given. Any other word starting with `--` is refused as an unknown option;
after a bare `--` every word is part of the name. `goal create --project` takes
an existing directory or a project already in the goal store, and a path the
store does not know has its symlinks resolved. A goal in a directory with no
sessions is stored and listed here, but the panel shows it only once that
project has a session.

### Session commands

`--session` takes a full session id or a unique prefix, in any project; a prefix
that matches several is refused with the matches listed (the first ten, then a
count). A title never names a session. Without `--session`, `move`, `rename`
and `reopen` act on the calling session:

1. the session the calling tmux pane (`$TMUX_PANE`) holds: for Claude Code,
   the one its live registry records for the running process (which follows
   `/clear` and `/resume`); otherwise the pane's tag and command line, following
   a Pi `/handoff`, `/fork` or `/clone`;
2. else, when the pane gives no session, the id in `SASSY_CODE_SESSION`;
3. else the command is refused and asks for `--session`.

The answer is used only when that session is mid-turn, as one running a command
through its agent is. Otherwise, or when two sessions could both be the caller,
the command is refused as unconfirmed and asks for `--session`. So a command
typed by hand from an idle agent pane needs `--session`, and so does one from
background work that outlives its turn. A Pi `/new` or `/resume` leaves no
trace the pane lookup can follow: the old session is idle, so it is refused.

`session done` always needs `--session`: a session that marks itself done
reopens on its next output. A session command acts in the session's own project:
`move` files it in a goal or slice of that project, or with `--loose` at the top
level, where it stays even if a parent session is in a goal. A goal from another
project, or a different `--project`, is refused. `rename` writes the harness's
title line, as `R` does.

A change prints one line with the ids it touched; `create` also names the
project. `done` and `reopen` are
separate verbs, so repeating one prints `no change` and succeeds. A refusal
prints one line on standard error and exits 1. An interrupted Pi rename can
leave ignored whitespace or report that the title was already written. An
unknown name lists the available ones and never creates anything. An open panel picks a
change up on its next refresh, about two seconds.

`--json` prints one object instead:

```json
{"ok": true, "action": "slice done", "changed": true, "project": "/path",
 "goal": {"id": "…", "name": "Auth v2", "done": false},
 "slice": {"id": "…", "name": "Sessions", "done": true},
 "session": null}
```

`slice` is `null` for goal commands and `session` for goal and slice commands. A
session command gives `"session": {"id": "…", "title": "…", "harness": "pi",
"project": "/path"}`, with `goal` and `slice` set only by a `move` into one. A
refusal with `--json` is
`{"ok": false, "action": "…", "changed": false, "error": "…"}` on standard
error. `list --json` is `{"ok": true, "action": "list", "changed": false,
"projects": [...]}`, each project holding `project`, `goals` and loose
`sessions`; a goal has `id`, `name`, `done`, `sessions` and `slices`, a slice
the same without `slices`, and a session `id`, `title`, `status`, `harness` and
`last_active` (epoch seconds). Goal and slice commands read the goal store.
Without `--project` they also look for the calling session, which parses its
transcript and any switched to from it; for a Pi caller that also reads the
first line of every transcript in its directory. A session command reads
only the transcripts it needs. `list` reads every transcript, so it takes a few
seconds on a large history. Run by a Pi agent from its own pane, `list` can
report that agent as `idle`, because the calling pane is left out and Pi's
process line carries no session id.

### Agent skill

[`agent/skills/sassy-code/SKILL.md`](agent/skills/sassy-code/SKILL.md) teaches a
coding agent these commands and when to use them. Sessions the panel launches
load it through [agent control](#agent-control). To use it in a session started
some other way, load it by hand and [install the command](#install-the-command)
so that `sassy-code` is on the agent's `PATH`.

## Agent control

Every session the panel launches, new or resumed, can manage your goals, slices
and sessions (a resumed Claude Code session may not get the instruction at once,
see below). The launch line adds, for that process only:

| What | Pi | Claude Code |
|---|---|---|
| the skill | `--skill <checkout>/agent/skills/sassy-code` | `--plugin-dir <checkout>/agent`, as `sassy-code:sassy-code` |
| a one-line instruction: mirror work organised into parts without being asked, otherwise only when asked | `--append-system-prompt` | `--append-system-prompt` |
| the `sassy-code` command | `agent/bin` prepended to `PATH` | the same |
| the session's id | `SASSY_CODE_SESSION` | the same |
| no permission prompt for `sassy-code` commands, and nothing else | Pi does not prompt | `--allowedTools 'Bash(sassy-code *)'` |

The pre-approval also matches a bare `sassy-code`, so the command on a session's
`PATH` refuses to run without arguments instead of opening the panel.

Nothing of yours is modified: no file under `~/.claude` or `~/.pi`, no installed
skill, no settings. Pi reads your `APPEND_SYSTEM.md` only when no
`--append-system-prompt` is given, so the panel passes your global file again
ahead of its own line. It looks for that file in `PI_CODING_AGENT_DIR` when the
panel has it set, and then sets the same value on the Pi launch line. When the
project has a `.pi/APPEND_SYSTEM.md`, the panel leaves the flag off and the
instruction with it: Pi loads the project file in a trusted project and your
global one otherwise. The skill and command are still there.

Claude Code records a conversation's system prompt, appended text included, on
its first request, and a resume sends that record until the conversation is
compacted. So a Claude Code session begun before agent control existed, or
outside the panel, gets the skill, the command and the pre-approval when the
panel resumes it, but not the instruction until it is compacted. The reverse
holds too: a session first launched with agent control keeps the instruction
when resumed with it off, until compacted.

A session started outside the panel gets none of this, even when the panel
adopts its pane; it does the next time the panel resumes it (the instruction as
above). A session already
running keeps what it was launched with.

Start with `SASSY_CODE_AGENT_CONTROL=0` to launch plain sessions; only the exact
value `0` turns agent control off. The launcher
hands the variable to the panel when it builds it, so a panel that is already
running is not changed: end it first with `tmux kill-session -t sassy-code`.

## Install the command

Run `sassy-code` from anywhere by linking `main` into a directory on your `PATH`.
Run this from inside the cloned repo so `$PWD` resolves to it:

```sh
mkdir -p ~/.local/bin && ln -s "$PWD/main" ~/.local/bin/sassy-code
```

`~/.local/bin` must be on `PATH`; add it in your shell config if it is not.

A real command also works in non-interactive shells, such as an agent's, and
inside a session the panel launched the injected `sassy-code` is found first, so
its refusal of a bare call holds. A shell alias is found ahead of it in shells
that load aliases. If you already have a `sassy-code` alias, remove it from your
shell config.

## How it works

`main` (bash) creates the narrow control panel and the viewer slot, then passes
the viewer pane id to `panel/` (Python, stdlib only, non-blocking), which reads
both harness stores, renders the list with `curses`, and drives tmux.

On `Enter`, the panel adopts an existing managed pane for the session if one
exists (when there are several, the one already in the viewer wins, so `Enter`
focuses the live session rather than swapping in a stale copy). Otherwise it
starts the harness for that session (`pi --session <id>` or `claude --resume
<id>`) in a new hidden single-pane window in the `sassy-code-bg` session, then
runs `tmux swap-pane -dZ` between that pane and the viewer and focuses the
viewer. Nothing is respawned or killed to switch. The displaced viewer process
is swapped into the background with its process, scrollback and cwd intact, and
re-selecting a live session swaps the same pane back instead of duplicating it.

For sessions running elsewhere, use the full session ID. If a short Pi ID
later matches several sessions and none exactly, the panel can't tell which
one is open and may start a second copy. `ps` can also make prompt text like
`pi -p summarize --session abc-123` look like a real session selector, so the
panel errs on the side of refusing. Put `--` before prompt text or, for a
non-persistent Pi run, put `--no-session` before the prompt.

For Pi, `/handoff`, `/fork` and `/clone` replace the session inside the same Pi
process; when the switched session is in the viewer, the highlight and recorded
current session follow the successor on the next refresh, and browsing another
row is never interrupted.

### Background lifecycle

A hidden pane stays alive while its last turn is unresolved: the last message is
a user turn or tool result, the assistant is still at `stopReason=toolUse` /
`stop_reason=tool_use`, or no terminal stop reason has been recorded. Once the
latest assistant message ends with a terminal reason (`stop`, `error`, `aborted`
for Pi; `end_turn`, `stop_sequence`, `max_tokens`, `refusal` for Claude Code),
the panel reaps the hidden pane after a short refresh grace period. Switching
away always starts that grace period instead of killing from a file-only
completion; the JSONL can lag the process. A Claude Code session with open
background tasks (announced in tool results, closed by a `<task-notification>`)
or with work still running is not reaped even after a terminal reason. The
visible session is never auto-reaped.

If a hidden agent exits on its own, the panel removes the leftover shell and
window. If you reopen a session while its reaped agent is still exiting,
press `Enter` or double-click just once. The panel stays responsive and retries
on idle refreshes for up to 10 seconds. It also waits if it can't check for a
running copy before starting one. Another key, click, scroll or leaving the
panel cancels the request. A copy running outside sassy-code still blocks
reopening with a warning until it exits.
The warning depends on the harness's process line naming the session; current Pi
does not, so an outside Pi copy may not be detected. For the same reason `D`
refuses to delete a live managed Pi session as liveness unknown, and a Pi
handoff made from a handoff may not be followed.
The warning requires the same harness and a session selector (a unique short ID
also works for Pi). A log reader, a disposable request (`pi --no-session` or
`claude --no-session-persistence`) or a session ID in text after `--` doesn't
count. A non-interactive agent that writes the session still blocks reopening.
Deletion is stricter: even a disposable agent naming the session can block it.

On `q` (and `Ctrl-C`) nothing is moved or killed: your client just detaches from
the `sassy-code` tmux session. The panel, viewer and every agent keep running,
and `sassy-code` reattaches to them. End the session for good with
`tmux kill-session -t sassy-code`.

You can inspect managed panes with:

```bash
tmux list-panes -a -F '#{pane_id} #{session_name} #{@sassy_session}'
```

The background session is disposable: `tmux kill-session -t sassy-code-bg`
stops any hidden sessions and the panel recreates it lazily on the next switch.

## Data source

The panel reads two on-disk stores and merges them into one list.

**Pi** — `~/.pi/agent/sessions/--<encoded-cwd>--/<ts>_<id>.jsonl`. Each file is
JSONL:

- first line: `{"type":"session", "id", "cwd", "timestamp", ...}`
  (`parentSession` points at the file this session was handed off, forked, or
  cloned from)
- `{"type":"session_info", "id", "parentId", "timestamp", "name"}` — set by `/name`; a panel rename links its title entry to the last persisted transcript entry
- `{"type":"message", "message": {"role", "content", "stopReason", ...}}`

**Claude Code** — `~/.claude/projects/<encoded-cwd>/<uuid>.jsonl` (honours
`CLAUDE_CONFIG_DIR`; the leading `/` of the cwd becomes `-`). These files have
no header: the first entry carrying `sessionId`, `cwd`, and `timestamp` supplies
the identity. `user` and `assistant` entries wrap an Anthropic message
(`stop_reason` in snake_case), and `summary` / `last-prompt` entries supply a
title or prompt reminder. Entries with `isSidechain: true` belong to subagents
and are ignored for status and preview. The panel also reads
`~/.claude/sessions/<pid>.json`, where each running Claude Code process reports
whether it is busy or only has background shells left.

Status is inferred from the transcript and live processes (timestamps are UTC,
rendered in the viewer's local zone):

| status | mark |
|---|---|
| in progress | `●` green |
| needs input | `◐` yellow, title too |
| idle | `·` dim |
| error | `✗` red |
| done | `✓` dim, title too |

`✗` means the agent stopped with an error (Pi's `error` stop reason or a
Claude Code API error). A failed tool call alone is not a session error.
If Claude Code is waiting for you to answer a question, the live session
shows `needs input`. Cancelling a Pi turn ends it without an error.

How each status is inferred, and the precedence between them, is in
[`docs/architecture.md`](docs/architecture.md#data-flow). A Claude Code session
stays in progress while its background agents, tests or builds run, even after
its own turn has ended. A dev server or watcher left running (`npm run dev`,
`vite`, `docker compose up`, `--watch`) does not count, so that session shows
needs input. The `✓` mark wins: a done session stays done even when its last
entry errored, so `x` also works as a way to file a failed session away. A
hidden session that finishes a turn gets an in-memory attention mark, cleared
when it is presented or starts a new turn and lost on restart. Attention never
keeps a pane process alive. Transcripts are cached by path, mtime and size, so
the refresh stays cheap.

## Files

- `main` — tmux launcher and layout; with arguments, the command line.
- `panel/` — the curses control panel package.
- `agent/skills/sassy-code/` — the Agent Skill that teaches a coding agent the
  command line.
- `agent/bin/` — the `sassy-code` command a launched session finds on its `PATH`.
- `agent/.claude-plugin/` — the manifest that lets Claude Code load `agent/` as a
  plugin.
- `tests/` — isolated tmux lifecycle, key-binding and unit tests.
- `docs/` — architecture, durable learnings, plans.
- `assets/` — the README screenshot, generated by `sassy-code-shot`.
- `bin/` — the vendored release script and its ignore list.
- `.agents/skills/` — project skills: `sassy-code-release` (runs
  `bin/release`) and `sassy-code-shot` (the screenshot fixture and renderer).
