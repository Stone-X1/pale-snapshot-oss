#!/bin/bash
# Real-Mac smoke test. Only synthetic data; optional caller-provided empty PRIVATE remote.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
[[ $(uname -s) == Darwin ]] || { echo 'This test requires a logged-in macOS GUI session.' >&2; exit 1; }
if [[ $# -gt 1 ]]; then echo 'Usage: validate-mac.sh [owner/empty-private-test-repo]' >&2; exit 2; fi
ROOT=$(mktemp -d "$HOME/PALE-Snapshot-Validation.XXXXXX")
SOURCE="$ROOT/source"
STATE="$ROOT/state"
mkdir "$SOURCE"
run() { python3 snapshot.py --state "$STATE" "$@"; }
cleanup() {
    code=$?
    trap - EXIT
    if [[ -f "$STATE/config.json" ]]; then
        run pause || { echo 'Warning: could not pause test agent.' >&2; code=1; }
        run remote-disable || { echo 'Warning: could not disable test remote.' >&2; code=1; }
    fi
    printf 'Synthetic validation evidence retained at %s\n' "$ROOT"
    exit "$code"
}
trap cleanup EXIT
printf 'Original\n' > "$SOURCE/Test.md"
run init "$SOURCE"
run mark first
printf 'Changed\n' > "$SOURCE/Test.md"
printf 'Second\n' > "$SOURCE/Second.md"
run snapshot
run restore first --file Test.md --to "$ROOT/old"
printf 'Original\n' | cmp - "$ROOT/old/Test.md"
run restore --to "$ROOT/latest"
cmp "$SOURCE/Test.md" "$ROOT/latest/Test.md"
cmp "$SOURCE/Second.md" "$ROOT/latest/Second.md"
run diff first --file Test.md | grep -F '+Changed'
run verify
if [[ $# -eq 1 ]]; then
    run remote-enable "$1" --confirm-upload
    run remote-disable
    run remote-enable "$1" --confirm-upload
    python3 snapshot.py recover-cloud "$1" first --to "$ROOT/cloud-first"
    printf 'Original\n' | cmp - "$ROOT/cloud-first/Test.md"
    python3 snapshot.py recover-cloud "$1" --to "$ROOT/cloud-latest"
    cmp "$SOURCE/Test.md" "$ROOT/cloud-latest/Test.md"
    cmp "$SOURCE/Second.md" "$ROOT/cloud-latest/Second.md"
fi
run install-copy
bash scripts/pale-snapshot --state "$STATE" status
run schedule
EXPECTED_VERSION=$(python3 snapshot.py --version)
AGENT_CONFIRMED=0
for attempt in $(seq 1 20); do
    if run status | python3 -c 'import json,sys; s=json.load(sys.stdin); sys.exit(not (s.get("agent_registered") and s.get("last_agent_success") and s.get("agent_version") == sys.argv[1]))' "$EXPECTED_VERSION"; then
        AGENT_CONFIRMED=1
        break
    fi
    sleep 2
done
if [[ "$AGENT_CONFIRMED" != 1 ]]; then
    run status
    echo "FAIL: scheduled agent did not report a successful run on version $EXPECTED_VERSION within 40 seconds." >&2
    exit 1
fi
run doctor
run status
echo 'PASS: synthetic Mac validation; does not establish long-term reliability.'
