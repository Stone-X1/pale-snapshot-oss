# PALE Snapshot

Independent, read-only Git snapshots of local Markdown workspaces. Built for macOS writers and Obsidian users who want recoverable history without turning the writing folder into a Git working tree.

[简体中文](docs/README.zh-CN.md) · [Architecture and limitations](docs/architecture.md) · [Contributing](CONTRIBUTING.md)

**Status:** 0.2.0 development preview. The 0.1.0 baseline passed a synthetic live Mac / GitHub recovery drill. This revision requires a fresh Mac acceptance run and long-term operational validation. Do not use this as your only backup.

## Design

- One working folder; the program never edits its source.
- Independent private bare Git repository outside the source, exact file bytes including attachments, without source attributes or filters.
- New commits only when content changes; fresh temporary index and compare-and-swap ref update protect existing history on capture failure.
- Per-profile lock; optional launchd schedule at login and twice per hour.
- Optional dedicated **private** GitHub repository, checked for visibility and repository ID before push. Local capture does not depend on network.
- Recovery into a **new** directory, never a reset or automatic merge of the working folder.

## Try a recovery before installing anything

You need Python 3.10+ and Git. On macOS or Linux, clone the public source and check out the exact reviewed tag or commit you want to test:

```sh
git clone https://github.com/Stone-X1/pale-snapshot-oss.git
cd pale-snapshot-oss
git checkout --detach YOUR_REVIEWED_TAG_OR_FULL_COMMIT
python3 snapshot.py --version
```

Replace `YOUR_REVIEWED_TAG_OR_FULL_COMMIT` before running the checkout command. If using a release ZIP instead, compare its checksum with the published manifest, extract it, and run the same commands below from the extracted folder.

This hands-on demo uses invented text and a small binary attachment, with all state in a new temporary directory. No scheduler, GitHub login, or existing workspace is involved.

```sh
(
  set -eu
  trial=$(mktemp -d)
  run() { python3 snapshot.py --state "$trial/state" "$@" >/dev/null; }
  mkdir -p "$trial/source/Attachments"
  printf '%s\n' 'The last ferry left at six.' > "$trial/source/Chapter.md"
  printf '\000\001\377' > "$trial/source/Attachments/sample.bin"

  run init "$trial/source"
  run mark first-draft
  printf '%s\n' 'The last ferry left at seven.' > "$trial/source/Chapter.md"
  run snapshot --message 'Change the departure time'

  run restore first-draft --to "$trial/recovered"
  printf '%s\n' 'The last ferry left at six.' | cmp - "$trial/recovered/Chapter.md"
  cmp "$trial/source/Attachments/sample.bin" "$trial/recovered/Attachments/sample.bin"
  printf '%s\n' 'The last ferry left at seven.' | cmp - "$trial/source/Chapter.md"
  printf 'Recovered draft: '; cat "$trial/recovered/Chapter.md"
  printf 'Current note:    '; cat "$trial/source/Chapter.md"

  mkdir "$trial/occupied"
  printf '%s\n' 'Keep me.' > "$trial/occupied/keep.txt"
  if run restore first-draft --to "$trial/occupied" 2>"$trial/refusal.log"; then
    echo 'ERROR: restore accepted an existing destination.' >&2
    exit 1
  fi
  printf '%s\n' 'Keep me.' | cmp - "$trial/occupied/keep.txt"
  test ! -e "$trial/occupied/Chapter.md"
  run verify
  echo 'PASS: attachment matched; occupied destination was left untouched.'
  printf 'Demo files: %s\n' "$trial"
)
```

Verified output, excluding the temporary path:

```text
Recovered draft: The last ferry left at six.
Current note:    The last ferry left at seven.
PASS: attachment matched; occupied destination was left untouched.
```

Snapshot sees files **on disk** when a capture runs; it cannot reconstruct every keystroke between captures. For experiments with editing history inside Obsidian, see [PALE Revisions](https://github.com/Stone-X1/pale-revisions-oss). Neither tool on the same disk is an independent backup if that disk fails.

## Quick start

Python 3.10+, Git 2.30+ recommended, macOS or Linux for core CLI. Only macOS supports the scheduler. No Python third-party dependencies. GitHub CLI (`gh`) is optional.

On macOS, run `bash install.command` and choose the folder to protect. The installer creates the first local snapshot and registers a user LaunchAgent. It does not change Obsidian settings or upload anything. An existing default profile can be refreshed without rebinding it. The installer adds `~/.local/bin/pale-snapshot`; it never edits your shell profile. `bash uninstall.command` pauses the selected agent and removes only the matching default launcher; it retains all data.

Manual setup:

```sh
python3 snapshot.py init "$HOME/Notes/Novel"
python3 snapshot.py status
python3 snapshot.py history
python3 snapshot.py restore --to "$HOME/Recovered-Notes"
```

Choose an existing Markdown folder. The restore destination must not exist. It appears only after all selected files have been written and checked; an existing folder, file or link is never replaced. The default state is `~/Library/Application Support/PALE Snapshot/default` on macOS and `~/.local/share/pale-snapshot/default` on Linux. Pass `--state DIR` before the subcommand to choose a separate profile. On macOS, `schedule` registers automatic runs and `pause` stops them without deleting anything. Verify `last_agent_success` and `agent_version` after the agent actually runs. Run `doctor` to check history, freshness, source access and agent installation. Sleep, logout, permissions and offline storage may delay captures.

Use a distinct `--state` directory per workspace. Rerun `schedule` after updating the program or Python.

## Optional remote backup

The public source repository and private data repository must never be the same. Ensure the source and all historical files (including deleted files) are appropriate to upload.

```sh
gh auth login --hostname github.com
gh repo create my-notes-history --private
python3 snapshot.py remote-enable OWNER/my-notes-history --confirm-upload
```

Replace OWNER. The repository must be empty and private at initial enrollment. After disabling a remote with this version, it can be re-enrolled only if its stored ID matches and its sole branch, main, is an ancestor of local main. A remote disabled with the older version lacks this enrollment record; use a new empty private repository instead. No force pushes or remote merges. The repository is not end-to-end encrypted. Changing visibility later or account compromise may expose historical data. Files exceeding GitHub's ordinary Git size limit block uploads, not local captures. `remote-disable` stops future uploads without deleting remote data. Keep a separate encrypted offsite backup for sensitive data.

## Recovery and operations

```sh
python3 snapshot.py snapshot --message 'Before major edits'
python3 snapshot.py mark first-draft
python3 snapshot.py history
python3 snapshot.py restore first-draft --to "$HOME/Recovered-First-Draft"
python3 snapshot.py restore first-draft --file 'Chapter.md' --to "$HOME/Recovered-Chapter"
python3 snapshot.py diff first-draft --file 'Chapter.md'
python3 snapshot.py verify
python3 snapshot.py doctor
python3 snapshot.py pause
```

The `--file` option is an exact relative path inside the workspace. `diff` outputs local Git diff text; do not paste private content into public issues. `doctor --network` additionally checks the enrolled remote identity. Three consecutive agent failures attempt a macOS notification, throttled to once per failure category per day; if the agent never starts, only an independent check can detect the failure. The normal agent log is limited to 256 KiB; a separate startup error log may need manual attention.

Moved folder: `python3 snapshot.py rebind "/new/path" --confirm`. New machine: `python3 snapshot.py recover-cloud OWNER/my-notes-history --to "$HOME/Recovered-Notes"` after `gh` authentication. For an independently backed-up bare repository, use `recover-repo /path/to/history.git --to /new/path`. Inspect recovered files before replacing anything. See the architecture document for limitations.

## Development

```sh
python3 -m unittest discover -s tests -v
bash -n install.command && bash -n uninstall.command
python3 scripts/audit-public.py
```

CI is configured for Python 3.10 and 3.13 on Linux and macOS; local tests do not establish live GitHub or launchd behavior. See [release checklist](docs/release.md) and [Mac acceptance instructions](docs/validation.md).

Never commit real workspace content, local state, logs, tokens, backup data or private fixtures. License: MIT (see LICENSE).
