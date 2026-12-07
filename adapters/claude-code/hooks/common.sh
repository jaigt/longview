# Shared by the longview hooks. Plain sh with no subprocess per directory level, so a hook outside a
# workspace costs one short shell run. Hook input is one JSON object on stdin.

# json_get PATH: the string at a dotted path from the top of the hook's JSON in $input (for example
# `tool_name` or `tool_input.file_path`), read with a real JSON parser so a value nested inside the
# tool's own arguments can never stand in for a top-level field. Prints nothing when the path is absent
# or not a string. Returns 3 when the input cannot be parsed or no parser is installed; callers that
# guard something must treat 3 as "unknown" and fail closed. Python runs isolated (-I) so a file in the
# working directory, which may be an untrusted project, is never imported.
json_get() {
  if command -v python3 >/dev/null 2>&1; then
    printf '%s' "$input" | python3 -I -c '
import json, sys
try:
    v = json.load(sys.stdin)
except Exception:
    sys.exit(3)
for k in sys.argv[1].split("."):
    v = v.get(k) if isinstance(v, dict) else None
if isinstance(v, str):
    sys.stdout.write(v)
' "$1"
  elif command -v jq >/dev/null 2>&1; then
    printf '%s' "$input" | jq -e -r --arg p "$1" 'getpath($p | split(".")) | if type == "string" then . else empty end' 2>/dev/null
    case $? in 0|1|4) return 0 ;; *) return 3 ;; esac
  else
    return 3
  fi
}

# find_ws DIR: print the nearest folder at or above DIR holding longview.yaml; nothing if none.
find_ws() {
  d=$1
  while [ -n "$d" ]; do
    if [ -f "$d/longview.yaml" ]; then
      printf '%s' "$d"
      return 0
    fi
    [ "$d" = "/" ] && return 1
    case "$d" in */*) d=${d%/*}; [ -z "$d" ] && d=/ ;; *) return 1 ;; esac
  done
  return 1
}

# json_escape TEXT: TEXT as the inside of a JSON string.
json_escape() {
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/	/\\t/g' | awk 'NR > 1 { printf "\\n" } { printf "%s", $0 }'
}

longview_bin() {
  printf '%s' "${CLAUDE_PLUGIN_ROOT:-$(CDPATH='' cd -- "$(dirname -- "$0")/../../.." && pwd)}/bin/longview"
}
