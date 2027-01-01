#!/usr/bin/env bash
# Agent control from the shell's side: the `agent/bin/sassy-code` shim refuses a
# bare call, and the launcher carries the switch to the panel. tmux is an
# isolated server.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
REAL_TMUX="$(command -v tmux)"
SOCKET="sassy-agent-bin-$$"
TMP="$(mktemp -d)"

cleanup() {
  "$REAL_TMUX" -L "$SOCKET" kill-server 2>/dev/null || true
  rm -rf "$TMP"
}
trap cleanup EXIT INT TERM

fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

mkdir -p "$TMP/bin"
printf '#!/bin/sh\nexec %q -L %q -f /dev/null "$@"\n' "$REAL_TMUX" "$SOCKET" > "$TMP/bin/tmux"
chmod +x "$TMP/bin/tmux"

# Never the real tmux server or home, should the shim open the panel after all.
status=0
out="$(env -u TMUX -u TMUX_PANE PATH="$TMP/bin:$PATH" HOME="$TMP" \
  SASSY_CODE_TMUX_CONFIG_ONLY=1 "$ROOT/agent/bin/sassy-code" 2>&1)" || status=$?
[ "$status" -ne 0 ] || fail "the shim accepted a bare call"
[ "$(printf '%s\n' "$out" | wc -l)" -eq 1 ] || fail "the refusal is not one line: $out"
case "$out" in
  'sassy-code: a command is required'*) ;;
  *) fail "the bare call printed: $out" ;;
esac
"$REAL_TMUX" -L "$SOCKET" list-sessions >/dev/null 2>&1 \
  && fail "the bare call started a tmux server"
printf 'PASS: the shim refuses a bare call\n'

# launch [VAR=value]: configure the isolated server as a launch from a shell
# with only that setting, then print the panel command its key binding holds.
launch() {
  env -u TMUX -u TMUX_PANE -u SASSY_CODE_AGENT_CONTROL \
    PATH="$TMP/bin:$PATH" HOME="$TMP" SASSY_CODE_TMUX_CONFIG_ONLY=1 "$@" "$ROOT/main"
  "$REAL_TMUX" -L "$SOCKET" list-keys -T prefix | grep -- '--new-session'
}

# This first launch starts the server, which keeps the `0` in its environment.
out="$(launch SASSY_CODE_AGENT_CONTROL=0)"
case "$out" in
  *'SASSY_CODE_AGENT_CONTROL=0 python3'*) ;;
  *) fail "the panel command does not carry SASSY_CODE_AGENT_CONTROL: $out" ;;
esac
printf 'PASS: the launcher carries the agent control switch to the panel\n'

"$REAL_TMUX" -L "$SOCKET" show-environment -g SASSY_CODE_AGENT_CONTROL \
  | grep -qx 'SASSY_CODE_AGENT_CONTROL=0' || fail "the server does not hold the 0"
out="$(launch)"
case "$out" in
  *"SASSY_CODE_AGENT_CONTROL='' python3"*) ;;
  *) fail "a launch without the variable leaves the server's 0: $out" ;;
esac
printf 'PASS: a later launch without the variable turns agent control back on\n'
