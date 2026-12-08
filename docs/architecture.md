# Architecture and limitations

Public source code is not a backup destination. Source files, credentials, state, logs and Git data belong outside it. State must be owned by the user and mode 0700. The OS account and state directory must be trusted; this is not a sandbox against malicious processes using the same account. Never use `recover-repo` with untrusted Git repositories/configuration.

Descriptor-relative traversal, no-follow opens and two inventories detect observed file changes. Symlinks, nonregular files, cloud placeholders, case/Unicode collisions and changed source identities are rejected. This is best-effort consistency, not APFS or a cross-file transaction: files can change between checks. Hard links and mounts are not security boundaries. Empty directories, xattrs, timestamps and full permissions are not represented. Source `.gitignore` does not define exclusions. External attachments and `.obsidian` require independent backup.

Raw Git blobs -> fresh index -> tree -> commit -> compare-and-swap ref. Source filters are not invoked. Pre-commit errors may leave unreachable blobs but not replace the main ref. If status records a previous commit, a missing or rewound history is refused rather than silently starting a new history. This is a consistency check, not tamper protection. No history pruning or aggressive GC is scheduled. Full scans read every file; binary history may grow. Power loss or disk failure can damage the state; independent backups remain essential.

Recovery validates the expected `workspace/` prefix, blob types/modes and colliding paths, and creates a new private directory with exclusive file creation. An interrupted restore may leave a partial new directory; retry into another. Destination parent must be trusted. No automatic merge or reset.

Cloud checks privacy, name and ID before push. The check and push are not atomic; later visibility changes or account compromise may expose old data. The tool does not store credentials; gh handles authentication. A blob exceeding 100 MiB in history prevents remote upload; other GitHub limits may still apply. No force push. Enrollment of a nonempty remote requires a previously recorded matching repository ID, exactly one remote branch (main), and proof its head is an ancestor of local main. Enrollment cannot be reconstructed from an old disabled profile without a saved ID.

Each state path derives its LaunchAgent label. Login and 00/30 minute scheduling is opportunistic, not a guaranteed recovery-point objective. Verify actual agent access to files. Status and logs are private. After three consecutive failures an executing agent attempts a generic macOS notification, throttled per category. It cannot notify if it never starts; doctor checks freshness (90 minutes), recorded history, source identity, registration, installed script and actual agent version. The normal agent log retains at most 256 KiB, while interpreter/bootstrap errors have a separate startup log not subject to that bound. Pause retains history.

## Migration

The earlier private prototype used a different Git tree prefix and config. No automatic migration or rewrite is implemented. Keep old history intact. Initialize new independent state on the actual working folder, verify recovery, and pause the old scheduler only after the new one succeeds. Never copy private history into the public source repository.

## Upgrades

Schema 1 remains compatible with 0.1.0. Re-run `schedule` from reviewed new source to copy the script and refresh the LaunchAgent; `install-copy` alone does not change the scheduler. Verify actual agent version and a real restore. The installer never changes the bound source; use explicit `rebind` for moves. Uninstall pauses an agent and removes only a byte-identical default launcher, retaining all state and history. A failed schedule may leave an agent paused; inspect doctor and re-run schedule with the known-good code.
