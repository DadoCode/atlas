"""Release ZIP security checks: a signed archive must contain one complete Atlas.app."""
from pathlib import Path
import sys
import zipfile

REQUIRED = (
    "Atlas.app/Contents/MacOS/Atlas",
    "Atlas.app/Contents/Info.plist",
    "Atlas.app/Contents/Resources/Atlas.html",
    "Atlas.app/Contents/Resources/start.py",
    "Atlas.app/Contents/Resources/Atlas.icns",
    "Atlas.app/Contents/Resources/apply-prebuilt-update.sh",
)
def verify(path):
    with zipfile.ZipFile(path) as bundle:
        files = bundle.infolist()
        names = [i.filename for i in files]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate archive paths")
        for info in files:
            name = info.filename
            if not name.startswith("Atlas.app/") or ".." in name or "//" in name or "\\" in name or len(name) > 400:
                raise ValueError("Unexpected archive path")
            mode = info.external_attr >> 16
            if (mode & 0o170000) == 0o120000:
                raise ValueError("Symlink prohibited")
        if not all(name in names for name in REQUIRED):
            raise ValueError("Missing required app resources")
        if sum(i.file_size for i in files) > 120_000_000:
            raise ValueError("App archive unexpectedly large")

if __name__ == "__main__":
    verify(Path(sys.argv[1]))
    print("Prebuilt Atlas app archive verified.")
