# Release gates

PALE Snapshot 0.2.0 is a development preview candidate, not a stable release.

## Code and public preview (M1–M3)

- [x] Keep public source and private data isolated.
- [x] Implement diagnostics, bounded normal agent logging, failure notifications, safe reconnect and non-destructive installation.
- [x] Implement single-file restore and history diff.
- [x] Include synthetic tests, a full-history CI audit, English/Chinese docs and an acceptance runner.
- [ ] Verify final candidate's CI and manually review the entire public history, including commit metadata and all public-facing documentation.
- [ ] Run the Mac acceptance script for this exact candidate.
- [ ] Maintainer confirms MIT notice, public visibility and release scope. Never change the backup-data repository visibility.
- [ ] Merge reviewed PR, tag the reviewed commit, and create a prerelease.

Example commands after review, approval and passing checks (not run automatically):

```sh
git switch main
git pull --ff-only
python3 scripts/audit-public.py
git tag -a v0.2.0 -m 'PALE Snapshot 0.2.0 development preview'
git push origin v0.2.0
gh release create v0.2.0 --verify-tag --prerelease --title 'PALE Snapshot 0.2.0' --notes-file CHANGELOG.md
```

CI builds a source-only preview archive with a SHA-256 manifest after the full test matrix. Download it from the workflow's artifacts; it is not a GitHub Release. For a local rebuild from the reviewed commit, run `python3 scripts/build-release.py --out /new/output/directory`. The output directory must be new and outside the repository. GitHub also provides source archives from the tag. Visibility is a separate maintainer decision. If a release asset is later added, build from the reviewed tag, not a private workspace.

## Daily use and stable release (M4–M5)

- [ ] Deploy to the selected real workspace with explicit scope and privacy consent.
- [ ] Verify actual scheduled captures over at least 30 days, including sleep/wake, logout/login and expected permissions.
- [ ] Exercise network interruption/retry, reconnect, Python upgrade, source relocation and partial restore failure.
- [ ] Measure snapshot time, history growth and restore time on representative data; optimize based on measurements, not assumptions.
- [ ] Validate independent disk/offsite restore (including Obsidian settings and external attachments).
- [ ] Close or document significant reliability defects, rerun CI and recovery drills, then assess stable release readiness.

The 30-day window is a proposed minimum observation period, not a guarantee of reliability. See validation.md for the handoff. No version number substitutes for evidence. Avoid GUI/plugin work or a new encryption design until the core backup is dependable.
