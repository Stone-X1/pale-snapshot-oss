# Changelog

## 0.2.0 — development preview candidate

- Diagnostics for stale snapshots, installed agent version, source and recorded history.
- Refuse missing or rewound history; bounded normal agent logs and throttled failure notifications.
- Safe reconnect of previously enrolled private remote, consistent disabled/pending status.
- Single-file restore and history diff; single-capture mark and rebind.
- Installed CLI, non-destructive uninstall and synthetic Mac acceptance runner.
- Expanded regression tests, CI history audit, source-only preview archive with SHA-256 and a synthetic benchmark.

Live acceptance for this revision and long-term stability remain open.

## 0.1.0 — development preview

- Separate public source and private workspace history.
- Raw Git blobs, fresh index and compare-and-swap ref update.
- Descriptor-relative traversal, collision checks, private per-profile state and scheduler.
- Private GitHub destination identity checks and history size guard.
- Non-overwriting restore, tags and explicit rebinding.
- Synthetic tests and Linux/macOS CI configuration.

Real macOS and live GitHub integration remain release gates.
