# Mac acceptance and daily-use validation

All test materials must be synthetic. The 0.1.0 baseline previously completed a real Mac snapshot, launchd RunAtLoad, private GitHub upload and two exact-byte restores. This is historical evidence, not validation of 0.2.0.

## Candidate smoke test

From the reviewed checkout:

```sh
bash scripts/validate-mac.sh
```

The script creates a fresh isolated folder, tests local capture, a tag, old and latest recovery, single-file restore, diff, Git integrity, installed launcher, scheduling and doctor. It waits for the new agent to execute and then pauses it on exit. It retains the synthetic files and status as evidence. It does not touch the real Vault. It does not require a GitHub data repository.

For a full cloud drill, create an **empty private synthetic test-data repository** and pass its owner/name as the only argument:

```sh
bash scripts/validate-mac.sh OWNER/empty-private-test-data
```

This additionally tests enrollment, upload, disabling/reconnecting, historical cloud restore, and byte comparison. The remote stays private and is not deleted. No real workspace or public source repository may be passed.

## Real workspace installation

After acceptance, use `bash install.command` and select the intended Markdown directory. Confirm attachments are actually inside it. If the default profile already exists, the installer will refresh it rather than silently changing its source. For a second workspace, create a distinct private state with `--state`. Keep the prior backup system until a successful new restore. Use independent Time Machine or encrypted offsite backup.

Verify `~/.local/bin/pale-snapshot doctor` and inspect the first recovered files in a new directory. Optional GitHub enrollment needs explicit approval of the entire history, including deleted files.

## Observation record

Keep the log privately, not in the public source repo. Record candidate commit/version, macOS/Python/Git version, time, scheduled capture result, offline retry, recovery result, file count and any failure. Do not record real note text, credentials or absolute private paths in public issues. A redacted reproduction or synthetic fixture is sufficient.

Suggested checks: after first install; after sleep/wake, logout/login and Python update; after network failure; weekly freshness/restore checks during the first month. Use separate backups to test independent recovery. The user must actually perform these checks; an automated test cannot certify them in advance.

## Synthetic performance baseline

Run `python3 scripts/benchmark.py --files 250 --bytes 4096` to measure initial, unchanged, changed and restore time plus history size in an isolated synthetic workspace. The runner checks exact restored contents and removes its own temporary data. CI runs a smaller smoke workload. Numbers are machine-dependent, not claims about actual Vault throughput; do not apply optimizations until a representative workload is measured.
