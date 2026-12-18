# Atlas for Mac — application code only

Atlas is a **local-first Mac workspace**. This public repository contains software, not a personal workspace. Data lives on the user’s Mac in `~/.atlas/atlas.sqlite3` with local backups in `~/.atlas/backups`.

## Updates

The original installed **Atlas 0.3** can check GitHub Releases and validates downloads using GitHub's SHA-256 digest. **Atlas 0.4 adds independently verifiable Ed25519 signatures**: every future update must include both `atlas-update.zip` and a matching 64-byte detached signature `atlas-update.zip.sig` made by the release signing key. The Atlas 0.4 binary pins the public verification key. The update source is fixed to `DadoCode/atlas`.

To activate the first signed release, the repository owner must add the signing secret `ATLAS_SIGNING_KEY_BASE64` to **Settings → Secrets and variables → Actions → Repository secrets**. The private raw key must NOT be committed, pasted into issues, or included in any release. The GitHub workflow refuses to publish if the secret is absent. Future source changes require the `VERSION` file to be bumped before publishing.

The update workflow builds the Swift application on a macOS runner, runs offline privacy tests, builds a four-file code-only update archive, signs it and creates a GitHub Release. The existing 0.3 updater checks only GitHub SHA-256 on the **first** upgrade to 0.4; subsequent upgrades verify an independent Ed25519 signature. Carefully review and verify the first release before installing it. The release signing key must not be shared with browser automations or third-party tools.

Atlas's local updater compiles the released Swift code on the Mac and preserves the SQLite database. It makes a rollback copy of the previous app. It does not require manually downloading installers for routine changes, but **the native Mac update/restart path still requires on-device testing**.

## Development

Application code: `Sources/Atlas.swift`, `Resources/Atlas.html`, `Resources/start.py`, `Resources/apply-update.sh` and `install.sh`. Release-signing tool: `Sources/SignRelease.swift`. Offline tests: `Tests/`.

The locally hosted service binds to `127.0.0.1` only, uses a random per-run token for saving, and persists the workspace to SQLite. Automatic update checks contact GitHub using HTTPS and send standard network metadata (such as IP address), but never workspace records or credentials.

## Important limitations

* **No private data on GitHub.** `.gitignore` rejects local database and backup files; automated scanners are an additional check but not a guarantee. Review changes before publishing.
* Native Mac binaries are ad-hoc signed after compilation, not Apple Developer ID signed/notarised.
* Mac compilation and the full user experience have to be tested on macOS; the Linux authoring environment cannot run WKWebView.
* The local backup directory is on the same disk; separate encrypted offline backups remain advisable.
* An attacker controlling the GitHub Actions workflow **and** the signing secret could still issue a malicious signed release. Protect repository admin access and the Actions signing secret.