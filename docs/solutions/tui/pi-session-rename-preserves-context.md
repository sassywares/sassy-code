---
title: Pi session renames preserve the active context branch
category: tui
tags: [pi, session, rename, transcript]
created: 2027-01-02
---

## Problem

Renaming a Pi session by appending a `session_info` entry without Pi's tree
metadata (`id`, `parentId`, and `timestamp`) could make Pi reopen the transcript
with empty context. This was reproduced in Pi's TUI, not only inferred from the
panel's parser: Pi resumes from its persisted entry tree, so an unlinked final
entry does not preserve the preceding conversation as the active branch.

## Root cause

Pi's native `session_info` entries are tree entries. A title line appended as
plain JSON has no place in the parent chain Pi follows on reopen. It also creates
a write race: Pi may append a live message while the panel is scanning or
publishing the title, so a title based on a stale tail can misrepresent the
active branch or interfere with the concurrent append.

## Solution

For Pi, `write_title()` routes to `_append_tree_title()` in `panel/parsers.py`.
It scans the transcript tail, chooses the last persisted entry as `parentId`,
and writes a fresh unique `id` and UTC `timestamp`. The append path checks that
the file and tail have not changed, reserves space before publishing the entry,
and refuses changed or incomplete writes rather than reporting success with a
stale leaf. Existing unlinked `session_info` entries are skipped when finding
the prior linked branch, allowing old panel-written titles to be handled safely.

## Prevention

`tests/test_session_rename.py` verifies the linked metadata and repeated rename
branch, refuses unreadable or changed tails, and simulates concurrent appends,
displaced publication, and short writes. Its installed-Pi test uses Pi's real
`SessionManager` to check reopened context and a live writer's parent linkage;
it skips when Node or Pi's session-manager module is unavailable.
