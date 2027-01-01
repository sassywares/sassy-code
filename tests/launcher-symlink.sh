#!/usr/bin/env bash
# Regression test: the launcher finds its own checkout when run through
# symlinks, as the documented `ln -s` install does. No tmux needed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP=""

cleanup() {
  if [ -n "$TMP" ]; then
    rm -rf "$TMP"
  fi
}
trap cleanup EXIT INT TERM

fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

TMP="$(mktemp -d)"
mkdir -p "$TMP/bin" "$TMP/other" "$TMP/project" "$TMP/sessions" "$TMP/claude"
ln -s "$ROOT/main" "$TMP/bin/absolute"
# A second link whose target is relative to its own directory, not the caller's.
ln -s absolute "$TMP/bin/relative"

# No calling session and no real store or transcripts.
run_link() {
  (
    cd "$TMP/other"
    env -u TMUX -u TMUX_PANE -u SASSY_CODE_SESSION \
      SASSY_CODE_STATE_DIR="$TMP/state" \
      PI_CODING_AGENT_SESSION_DIR="$TMP/sessions" \
      SASSY_CODE_CLAUDE_SESSION_DIR="$TMP/claude" \
      "$@"
  )
}

for link in absolute relative; do
  out="$(run_link "$TMP/bin/$link" goal create --project "$TMP/project" "Via $link" 2>&1)" \
    || fail "$link symlink: $out"
  case "$out" in
    "created goal \"Via $link\""*) ;;
    *) fail "$link symlink printed: $out" ;;
  esac
done
grep -q 'Via relative' "$TMP/state/goals.json" \
  || fail "the goal is not in the temp store"
printf 'PASS: the command line runs through absolute and relative symlinks\n'
