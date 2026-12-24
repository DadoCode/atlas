"""The local Mac installer must reject a malicious archive without touching Atlas."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Tests"))
from verify_prebuilt_package import verify

class PrebuiltUpdateTests(unittest.TestCase):
    def test_rejects_path_traversal_and_keeps_previous_app(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            app = home / "Applications" / "Atlas.app"
            binary = app / "Contents" / "MacOS" / "Atlas"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"ORIGINAL ATLAS APP")
            malicious = home / "untrusted.zip"
            with zipfile.ZipFile(malicious, "w") as z:
                z.writestr("Atlas.app/Contents/MacOS/Atlas", b"malicious app")
                z.writestr("Atlas.app/../outside", b"traversal")
            with self.assertRaises(ValueError):
                verify(malicious)
            env = {**os.environ, "HOME": str(home)}
            proc = subprocess.run(
                ["/bin/bash", str(ROOT / "Resources" / "apply-prebuilt-update.sh"),
                 str(malicious), "0.12.1", "99999999", str(app)],
                capture_output=True, text=True, env=env, timeout=20
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(binary.read_bytes(), b"ORIGINAL ATLAS APP")
            self.assertTrue((home / ".atlas" / "updates" / "last-update-status.txt").exists())

if __name__ == "__main__":
    unittest.main()
