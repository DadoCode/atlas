# Atlas — open-source-first development

The user's priority is a quiet, local-first desktop workspace for organising their digital life, not a collection of disconnected features.

## Reuse-before-build rule

Before implementing any significant new component:

1. Identify existing maintained open-source implementations.
2. Check that their licence permits the intended integration and distribution, including obligations for modified or distributed source.
3. Verify their platform fit (macOS / existing Swift + Python + HTML), local-data model, authentication requirements, dependency weight, maintenance and security.
4. Prototype the smallest reusable component and test it against the user's current data format. Preserve IDs and user edits.
5. Only implement custom code if borrowing would cost more complexity than it saves.

Never upload personal SQLite, JSON workspaces, email credentials or conversation history to this public repository.

## Shortlist — evaluation candidates, not installed dependencies

| Need | Candidate | Licence / caveat | Integration view |
| --- | --- | --- | --- |
| Rich project notes | [Tiptap](https://github.com/ueberdosis/tiptap) | MIT for core; check each optional extension | Relatively focused; evaluate before writing an editor |
| Structured notes / personal knowledge graph | [TriliumNext](https://github.com/TriliumNext/Trilium) | AGPL-3.0 | Inspect UI/data features; wholesale adoption unlikely to suit the lightweight current app |
| Document/database views | [AppFlowy](https://github.com/AppFlowy-IO/AppFlowy) | AGPL-3.0 | Learn from navigation and views; heavy to embed |
| Documents / block canvas | [AFFiNE](https://github.com/toeverything/AFFiNE) and [BlockSuite](https://github.com/toeverything/blocksuite) | Mixed by component, verify exact package | Evaluate editor blocks selectively; never assume repo-wide MIT |
| Unified mail | [Mailspring](https://github.com/Foundry376/Mailspring) | GPL-3.0; separate sync engine | Already solves Gmail/Outlook email UX, but embedding can be high-cost and have copyleft implications |
| Alternative unified mail | [Thunderbird](https://www.thunderbird.net/) | MPL-2.0 (individual files may vary) | Use as reference and investigate safe integration, not wholesale copy |

## Next engineering priorities

1. Fix export JSON in the macOS WKWebView: a toast currently reports success even where no file is saved; implement a native save panel and show success only after a real write.
2. Make collection grouping and editing easy. TV media gets a primary genre plus existing viewing progress; books get meaningful subjects; use the existing workspace schema without erasing data.
3. Keep projects, notes, links, research and communications together in contextual project pages.
4. Compare Gmail API + Microsoft Graph OAuth against maintained mail-client components for actual unified inbox functionality; do not use Apple Mail (user does not use it).
5. Keep updates signed, minimally interactive and data-preserving.

## Scope boundaries

- Source code on GitHub is not the user's private workspace on the Mac.
- An open-source product's feature does not imply Atlas has it.
- GitHub integration does not confer access to the Mac's SQLite database.
- Avoid forcing a new platform, account or subscription unless a concrete feature demands it.
