---
name: sassy-code
description: Organise coding sessions into goals and slices with the sassy-code command line. Use when the work is visibly organised into parts (a goal with slices, a plan with phases), or when the user asks to organise, file, rename or mark sessions, goals or slices. Do not use for ordinary one-off work.
---

# sassy-code

sassy-code is the user's panel that lists coding sessions per project, grouped into goals and slices. The `sassy-code` command changes what that panel shows.

## When to act

- The work is visibly structured (a goal with slices, a plan with phases): mirror it without being asked. Create the goal and slices for the structure you are working on, file your own session and those you started or coordinate, and mark the slices and goal of this work done as they finish.
- Unless the user asks: never move a session already filed in a goal or slice (`list` shows where each is), and never rename, reopen or mark done anything you did not create in this piece of work.
- Otherwise act only when asked. Never invent a goal for one-off work.

## Model

Project (a directory) > goal > slice (optional) > sessions. Goal names are unique in a project, slice names within their goal, ignoring case. A session in no goal or slice is *loose*.

## Commands

| Command | Does |
|---|---|
| `sassy-code list` (`--all`, `--project DIR`) | goals, slices and sessions with their ids |
| `sassy-code goal create Auth rewrite` | new goal |
| `sassy-code goal rename --goal "Auth rewrite" Auth v2` | rename a goal |
| `sassy-code goal done --goal "Auth v2"` | mark a goal done |
| `sassy-code goal reopen --goal "Auth v2"` | reopen it |
| `sassy-code slice create --goal "Auth v2" Tokens` | new slice in a goal |
| `sassy-code slice rename --goal "Auth v2" --slice Tokens Token store` | rename a slice |
| `sassy-code slice done --goal "Auth v2" --slice "Token store"` | mark a slice done |
| `sassy-code slice reopen --goal "Auth v2" --slice "Token store"` | reopen it |
| `sassy-code session move --goal "Auth v2" --slice "Token store"` | file your session (omit `--slice` for the goal itself) |
| `sassy-code session move --loose` | take it out of its goal |
| `sassy-code session rename Token refresh` | retitle your session |
| `sassy-code session done --session ID` | mark another session done |
| `sassy-code session reopen --session ID` | reopen it (without `--session`, yours) |

Never run `sassy-code` with no arguments. A session the panel launched usually refuses it, but a shell alias of the same name bypasses that refusal, and then it can open the panel or switch your tmux client.

## Addressing

- `--goal` and `--slice` take a name or an id. A slice name needs `--goal` beside it; a slice id works alone.
- `--session` takes a session id or a unique prefix, never a title.
- Bare words are the new name. Put a bare `--` before a name containing a `--word`; options go before the `--`.
- Goal and slice commands act in your session's project, but silently fall back to the current directory's when you cannot be confirmed as a session. Check the `in project …` path a create prints: a goal in a directory with no sessions is not shown in the panel.
- Pass `--project DIR` after an in-process session switch, when your working directory is not the project root, or for another project. For session commands, `--session` is enough.
- Add `--json` when you need ids from the output. Ids survive renames.

## Which session is yours

Without `--session`, `session move`, `rename` and `reopen` work out which session is calling. If that is refused (`could not be confirmed` or `cannot tell which session`), pass `--session ID`. After an in-process session switch (Pi `/new` or `/resume`, Claude Code `/clear`), always pass it.

To find your id, run `sassy-code list`. A session line reads `title  [status] [harness]  id`. Match on the title first: the session's name if it has one, otherwise usually its first user message, cut to 60 characters (`--json` gives it in full). `in_progress` is only supporting evidence: your own Pi session can show `idle` while it is working, and a just-switched session can show `idle` while a different one shows `in_progress`. If no row clearly fits, or several do, ask the user. Never act on a guess.

## Done

- `session done` needs `--session`. Do not mark your own session done: your next output reopens it. A session that orchestrates others marks its workers once they have finished.
- Anyone may mark goals and slices done.
- Moving a session into a done goal or slice reopens that target, and creating a slice in a done goal reopens the goal. Moving into a slice of a done goal leaves the goal above it done, which needs `goal reopen`. File first, mark done after.

## Failures and limits

- A refusal exits non-zero, prints one line on standard error and changes nothing. Read it and fix the command; do not retry it unchanged. An unknown goal or slice name lists the ones that exist.
- `no change` with exit 0 is success.
- Nothing can be deleted or started from here, and a session cannot move to another project. The user can undo any of these changes in the panel.

## Example

A plan with three phases, mirrored. Run `sassy-code list` first and reuse a goal that already covers the work.

```sh
sassy-code goal create Billing migration
sassy-code slice create --goal "Billing migration" Schema
sassy-code slice create --goal "Billing migration" Backfill
sassy-code slice create --goal "Billing migration" Cutover
sassy-code session move --goal "Billing migration" --slice Schema
# when the phase is finished
sassy-code slice done --goal "Billing migration" --slice Schema
sassy-code session move --goal "Billing migration" --slice Backfill
```
