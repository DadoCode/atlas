"""Fail-closed checks for accidentally published Atlas data and identifiers.

The private denylist is NEVER stored in Git. Supply ATLAS_PRIVATE_TERMS in
GitHub Actions, or create an ignored .atlas-private-terms file for local use.
One case-insensitive literal term per line. Blank lines and # comments ignored.
Do not echo terms to logs or exception messages.
"""
from pathlib import Path
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_FILE = ROOT / ".atlas-private-terms"
REQUIRED = (
    "Sources/Atlas.swift",
    "Resources/Atlas.html",
    "Resources/start.py",
    "Resources/Atlas.icns",
)
BLOCKED_NAMES = (
    "workspace.json", ".sqlite", ".db", ".env", ".pem", ".p12", ".p8",
    "backup", "personal-starter", "signing-secret", "private-key",
)
TEXT_EXTENSIONS = {
    ".html", ".htm", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".py",
    ".swift", ".sh", ".md", ".txt", ".json", ".yaml", ".yml",
    ".css", ".toml", ".xml", ".csv", ".svg", ".gitignore",
}


def fail(message):
    raise SystemExit("Atlas publication blocked: " + message)


def private_terms():
    # An explicitly configured empty secret must NOT fall back silently.
    if "ATLAS_PRIVATE_TERMS" in os.environ:
        source = os.environ["ATLAS_PRIVATE_TERMS"]
    elif PRIVATE_FILE.is_file():
        source = PRIVATE_FILE.read_text(encoding="utf-8")
    else:
        fail("private terms are not configured (ATLAS_PRIVATE_TERMS or local ignored file).")
    terms = []
    for line in source.splitlines():
        term = line.strip()
        if term and not term.startswith("#"):
            terms.append(term.casefold())
    if not terms:
        fail("the private-terms list is empty.")
    return tuple(terms)


def files_to_scan():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if relative == Path(".atlas-private-terms"):
            continue
        if any(part in {".git", ".atlas", "__pycache__", "dist", "build", ".venv", "node_modules"} for part in relative.parts):
            continue
        yield path, relative


def main():
    terms = private_terms()  # No secret = no publishing.
    for name in REQUIRED:
        if not (ROOT / name).is_file():
            fail("a required application source file is missing.")
    for path, relative in files_to_scan():
        filename = relative.as_posix().casefold()
        # This one synthetic security regression test is source code, not a user backup.
        # Keep all other backup-like paths blocked, even under Tests/.
        if filename != "tests/test_complete_backup.py" and any(bad in filename for bad in BLOCKED_NAMES):
            fail("a path matches a private-file pattern.")
        if relative.suffix.lower() not in TEXT_EXTENSIONS and path.name != ".gitignore":
            continue
        try:
            content = path.read_text(encoding="utf-8").casefold()
        except (UnicodeError, OSError):
            fail("a source text file could not be inspected.")
        if any(term in filename or term in content for term in terms):
            fail("private content was detected in the source tree.")
    html = (ROOT / "Resources/Atlas.html").read_text(encoding="utf-8")
    if "window.ATLAS_LOCAL_DATA" not in html:
        fail("the expected local-storage integration was not found.")
    print("Atlas publication scan passed (heuristic safeguard, not a full privacy audit).")


if __name__ == "__main__":
    main()
