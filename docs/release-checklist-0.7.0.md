# Atlas 0.7.0 — release acceptance checklist

This candidate combines the three merged development batches on main and changes **no existing user workspace**. Do not publish solely because CI passes.

## Automated gate
- All five macOS PR jobs must pass: native Swift compilation, local privacy, security endpoints, saved-workspace round-trip, and full browser click-through.
- Run the publication audit with `ATLAS_PRIVATE_TERMS` set from an **Actions secret** before signing. The secret contains one owner-chosen private string per line; never commit or print it. Empty/unset intentionally blocks release.
- The `atlas-release` GitHub Environment must have the owner as a **required reviewer** (check the GitHub environment Settings UI). Its YAML name alone does not enable approval.
- Release workflow must be dispatched from **main**, after `VERSION` has been changed to `0.7.0` and tested. The signed release tag must refer to the same `GITHUB_SHA` that built the archive.
- No changes to `Resources/apply-update.sh` or signature/allowlist format.

## Real Mac acceptance (use a private copy of real data; no uploads)
1. Before installing anything: quit Atlas, make a separate copy of `~/.atlas/atlas.sqlite3`, `~/.atlas/backups/` and `~/.atlas/wallpaper.bin` if present. Export the workspace JSON from Atlas > Local data, and keep the copy somewhere safe. Do not put personal data in GitHub.
2. For a full source-installer test, use a **separate macOS user account** or test Mac, since `install.sh` writes to `$HOME/Applications/Atlas.app`. For service/UI tests, an isolated `ATLAS_HOME` is sufficient but does not isolate the app installation. Do not overwrite the everyday Atlas app/database for preliminary tests. Check the installed Info.plist reports 0.7.0. Installing from source is *not* the same as testing the signed updater.
3. Upgrade a *copy* of a genuine 0.6.0 database. Compare counts, titles, IDs, links, notes, bookmarks, books, sticky tasks, check-ups and settings before/after. Check renamed/custom areas and old `related` references remain valid.
4. In the actual native Atlas window, type a sticky title and immediately Cmd+Q. Reopen and check the final characters are saved. Try the same with a project note. On a forced failed save, Atlas should prevent quitting and offer an export path.
5. Restart the app: homepage pins, custom areas, shortcut order, wallpaper, GitHub username, follow-ups and cross-collection links must persist. Click every visible panel and ensure no JavaScript/browser-console errors.
6. Confirm the local page without its access token gives HTTP 403, and clicking Atlas external links opens the expected website without embedding workspace data in the address.
7. A full live signed-update test cannot run before publication without a separate staging release feed/key. Review archive and signature generation in CI first. After explicitly approving the public release, perform the real v0.6.0 → v0.7.0 updater test on a disposable macOS account/test Mac with a copied database. Check signature verification, compilation, app replacement, unchanged data, and retained rollback app. Do not first test the release against your only copy of real data.
8. Only then approve the `atlas-release` environment and dispatch the manual release from main. Confirm `v0.7.0` tag target, ZIP SHA/signature and publication assets before upgrading the everyday app.

## Current limitations
- The daily SQLite backup and companion wallpaper backup are local, unencrypted and not an off-device backup. Wallpaper is **not** embedded in the JSON workspace export.
- A very malformed existing item can still cause the page's validation to enter protective read-only mode; it should not overwrite the database. A recovery/quarantine flow is a later change.
- Real Google/Microsoft inbox integration remains research-only.
- Updater's installation script is bundled in the previously installed app and is not delivered in the four-file signed update; changes to that script require reinstalling.
