# Shared by the longview hooks. Plain sh with no subprocess per directory level, so a hook outside a
# workspace costs one short shell run. Hook input is one JSON object on stdin.

# json_str KEY: the first string value for KEY in $input (paths with escaped quotes are not handled;
# such a path is treated as outside a workspace).
json_str() {
  printf '%s' "$input" | tr -d '\n' | sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p"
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
