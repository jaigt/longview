#!/bin/sh
# Make longview's skills available to OpenAI Codex by linking each skills/<name> folder into a Codex
# skills folder. Codex follows symlinked skill folders, so a `git pull` in this repo updates them.
#
#   adapters/codex/install.sh [--dest DIR] [--copy] [--dry-run] [--uninstall]
#
#   --dest DIR    where to link them (default: $HOME/.agents/skills, Codex's user skills folder; use
#                 WORKSPACE/.agents/skills to make them available in one workspace only)
#   --copy        copy instead of linking (re-run after updating the repo)
#   --dry-run     print what would change and change nothing
#   --uninstall   remove the longview-* entries this script made
#
# Entries are named longview-<skill>, so they are easy to find and remove. The script touches nothing
# outside DEST. The CLI is a separate prerequisite: see the README (uv tool install).
set -eu

repo=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
dest="${HOME}/.agents/skills"
mode=link
dry=0
uninstall=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dest) dest=$2; shift 2 ;;
    --copy) mode=copy; shift ;;
    --dry-run) dry=1; shift ;;
    --uninstall) uninstall=1; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

run() {
  if [ "$dry" = 1 ]; then echo "would run: $*"; else "$@"; fi
}

if [ "$uninstall" = 1 ]; then
  for entry in "$dest"/longview-*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    run rm -rf "$entry"
  done
  echo "removed longview skills from $dest"
  exit 0
fi

[ -d "$dest" ] || run mkdir -p "$dest"
for skill in "$repo"/skills/*/; do
  skill=${skill%/}
  [ -f "$skill/SKILL.md" ] || continue
  name=longview-$(basename "$skill")
  target="$dest/$name"
  if [ -e "$target" ] || [ -L "$target" ]; then
    run rm -rf "$target"
  fi
  if [ "$mode" = copy ]; then
    run cp -R "$skill" "$target"
  else
    run ln -s "$skill" "$target"
  fi
  echo "$mode $name: $skill -> $target"
done

if command -v longview >/dev/null 2>&1; then
  echo "longview CLI: $(command -v longview)"
else
  echo "longview CLI not found on PATH. Install it (needs uv):"
  echo "  uv tool install \"longview[yfinance] @ git+https://github.com/jaigt/longview\""
fi
echo "Start a new Codex session in your workspace folder; type \$ or /skills to see the longview skills."
