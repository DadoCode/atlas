# Atlas 0.12 — bundled desktop update

The first consolidated release after Atlas 0.8, covering all features merged since then.

## Everyday workspace

- Collapsible book subjects and TV genres, including quick edits to viewing progress and categories.
- Spaces for Career, Research, Business, Personal or any user-defined area, preserving existing project links.
- Project workspaces with notes, context, next actions, connected entries, saved links, local documents and related email references.
- Native drag-and-drop movement between Spaces, quick selectors, archive/restore, Cmd+Z move undo, and inline renaming.
- Home dashboard with quick capture, upcoming and overdue tasks, recently changed projects, follow-ups and customizable widgets.
- Task list/board with status, priority, deadlines and reusable checklists.
- Calendar combining internal deadlines, project updates and follow-ups; optional on-demand external events through Mailspring.
- Universal search across projects, notes, tasks, deadlines, follow-ups, books, TV, bookmarks and attachment names.
- Safe Markdown preview for project notes.

## Desktop, data and backups

- Native macOS Open/Save panels for JSON. Import now waits for previous saves and **creates a verified full backup before overwriting any workspace records**.
- One-click ZIP backup of a consistent SQLite snapshot, locally attached documents and wallpaper. Local email bridge credential files are not included.
- On-disk attachments are private and not included in JSON exports; use complete backups to protect them.
- Existing local database and record IDs are preserved; there is no account, subscription, cloud upload or forced migration.
- Signed update installer validates the release archive, recompiles the app, and keeps the previous app bundle for rollback.

## Email and calendar — optional, not automatic

Atlas offers a locally connected Mailspring bridge for Gmail/Outlook. Mailspring must be installed, signed into the user's accounts and configured to expose its local MCP server. Mail search/reading and linked thread references are available; writing a reply creates a draft requiring review and sending **in Mailspring**. Atlas does **not** send emails.

External calendar events are read from the bridge on request, not saved into the Atlas workspace. No connected accounts can be fully integration-tested before the user signs in on the Mac. This release does not promise direct OAuth sign-in inside Atlas or native sending.

## Verification / release gates

- Six macOS CI jobs: browser UI flows, native Swift compile, data roundtrip, privacy, HTTP service security and local integration tests.
- Full backup ZIP and source SQLite integrity checks.
- Import regression: imported JSON must have an existing complete backup before success.
- Release signing and publishing remains subject to the user's **single final deployment approval**. Do not approve the older v0.9 pending run.
