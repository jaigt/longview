#!/bin/sh
# PostToolUse on Edit, Write and MultiEdit: when the edited file is inside a longview workspace, run
# `longview validate` and hand any problems back to Claude (exit 2, problems on stderr). Outside a
# workspace it exits at once.
. "$(dirname -- "$0")/common.sh"
input=$(cat)
file=$(json_get tool_input.file_path)
[ -n "$file" ] || exit 0
case "$file" in
  /*) ;;
  *) file="$(json_get cwd)/$file" ;;
esac
root=$(find_ws "${file%/*}") || exit 0

out=$("$(longview_bin)" validate --workspace "$root" 2>&1)
code=$?
case $code in
  0) exit 0 ;;
  1|2)
    printf 'longview validate reports problems in the workspace after this edit (%s). Fix them before moving on:\n%s\n' "$root" "$out" >&2
    exit 2 ;;
  *)
    printf '{"systemMessage": "longview: could not validate this edit: %s"}\n' "$(json_escape "$(printf '%s' "$out" | tail -n 3)")"
    exit 0 ;;
esac
