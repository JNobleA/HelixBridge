# Low-priority follow-ups from Windows QA

Deferred after the v0.2.1 preview checks.

- L1. Check synced modulation Speed and Rate on hardware before deciding
  whether to add a warning. See the [hardware checklist](HARDWARE.md).
- L2. A delay Time edit can warn when sync is enabled only in an unused snapshot.
- Decide how the connection helper should handle an empty Claude Desktop
  config file. It currently refuses it.
- Explain when users can remove a preserved `.venv-backup-*` after setup recovery.
- Offer a compact inspection summary with details per block. The largest
  response in Windows QA was about 93,700 characters.
