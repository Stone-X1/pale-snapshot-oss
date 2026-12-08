#!/bin/bash
set -euo pipefail
export PATH="${PATH:-/usr/bin:/bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd -- "$(dirname -- "$0")"
if [[ $(uname -s) != Darwin ]]; then echo 'Use the CLI on non-macOS systems.' >&2; exit 1; fi
command -v python3 >/dev/null || { echo 'Install Python 3.10+ first.' >&2; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || { echo 'Python 3.10+ required.' >&2; exit 1; }
command -v git >/dev/null || { echo 'Install Git first.' >&2; exit 1; }
STATE="$HOME/Library/Application Support/PALE Snapshot/default"
if [[ -e "$STATE/config.json" ]]; then
    echo 'Existing PALE Snapshot profile found. No source will be changed.'
    if [[ $# -gt 0 ]]; then echo 'Existing profile: explicit source argument refused; use rebind separately.' >&2; exit 1; fi
    python3 snapshot.py status
    read -r -p 'Refresh installed program and schedule? [y/N] ' answer
    [[ $answer == y || $answer == Y ]] || exit 0
else
    if [[ $# -gt 0 ]]; then SOURCE="$1"; else
        SOURCE=$(osascript -e 'POSIX path of (choose folder with prompt "Select the workspace to back up (not your home directory).")')
    fi
    printf '\nSource: %s\nState:  %s\nNo cloud upload. No source changes.\n' "$SOURCE" "$STATE"
    read -r -p 'Initialize this workspace? [y/N] ' answer
    [[ $answer == y || $answer == Y ]] || exit 0
    python3 snapshot.py init "$SOURCE"
fi
python3 snapshot.py schedule
python3 snapshot.py status
BIN="$HOME/.local/bin"
mkdir -p "$BIN"
if [[ -e "$BIN/pale-snapshot" || -L "$BIN/pale-snapshot" ]]; then
    if [[ ! -L "$BIN/pale-snapshot" ]] && cmp -s scripts/pale-snapshot "$BIN/pale-snapshot"; then
        echo 'CLI launcher already installed.'
    else
        echo 'Existing CLI launcher left untouched. Use installed snapshot.py directly.'
    fi
else
    (set -o noclobber; cat scripts/pale-snapshot > "$BIN/pale-snapshot")
    chmod 700 "$BIN/pale-snapshot"
fi
printf 'CLI: ~/.local/bin/pale-snapshot status\\n'
printf '\nFirst local capture and agent registration are separate. Check last_agent_success after the agent runs.\n'
