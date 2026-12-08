#!/bin/bash
# Remove the scheduler and our exact launcher; retain all history and config.
set -euo pipefail
export PATH="${PATH:-/usr/bin:/bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd -- "$(dirname -- "$0")"
STATE="$HOME/Library/Application Support/PALE Snapshot/default"
if [[ $# -gt 0 ]]; then STATE="$1"; fi
[[ -f "$STATE/config.json" ]] || { echo 'No configured profile at the selected state.' >&2; exit 1; }
printf 'Pause scheduler and remove matching default CLI launcher? All data and history will remain. [y/N] '
read -r answer
[[ $answer == y || $answer == Y ]] || exit 0
python3 snapshot.py --state "$STATE" pause
BIN="$HOME/.local/bin/pale-snapshot"
if [[ "$STATE" == "$HOME/Library/Application Support/PALE Snapshot/default" && -f "$BIN" && ! -L "$BIN" ]] && cmp -s scripts/pale-snapshot "$BIN"; then
    rm -- "$BIN"
fi
printf 'Paused. Data retained at: %s\\n' "$STATE"
