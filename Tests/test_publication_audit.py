"""Check that the publication gate fails closed without exposing private matches."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AUDIT = Path(__file__).with_name("audit_publication.py")
REQUIRED = ("Sources/Atlas.swift", "Resources/Atlas.html", "Resources/start.py", "Resources/Atlas.icns")


class PublicationAuditTests(unittest.TestCase):
    def run_audit(self, private_terms=None, include_match=False):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "Tests").mkdir()
            (root / "Tests" / "audit_publication.py").write_bytes(AUDIT.read_bytes())
            for file in REQUIRED:
                path = root / file
                path.parent.mkdir(exist_ok=True)
                path.write_text("window.ATLAS_LOCAL_DATA" if path.name == "Atlas.html" else "dummy", encoding="utf-8")
            sentinel = "made-up-secret-phrase-for-fixture"
            if include_match:
                (root / "Resources" / "start.py").write_text(sentinel, encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k != "ATLAS_PRIVATE_TERMS"}
            if private_terms is not None:
                env["ATLAS_PRIVATE_TERMS"] = private_terms
            result = subprocess.run([sys.executable, str(root / "Tests" / "audit_publication.py")],
                                    env=env, capture_output=True, text=True, timeout=10)
            return result, sentinel

    def test_unconfigured_refuses_release(self):
        result, _ = self.run_audit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not configured", result.stdout + result.stderr)

    def test_configured_list_passes_clean_source(self):
        result, _ = self.run_audit(private_terms="made-up-secret-phrase-for-fixture")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_private_match_is_blocked_without_echo(self):
        result, sentinel = self.run_audit(private_terms="made-up-secret-phrase-for-fixture", include_match=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(sentinel, result.stdout + result.stderr)

    def test_synthetic_backup_regression_is_allowed_but_other_backup_files_are_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "Tests").mkdir()
            (root / "Tests" / "audit_publication.py").write_bytes(AUDIT.read_bytes())
            for file in REQUIRED:
                path = root / file
                path.parent.mkdir(exist_ok=True)
                path.write_text("window.ATLAS_LOCAL_DATA" if path.name == "Atlas.html" else "dummy", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k != "ATLAS_PRIVATE_TERMS"}
            env["ATLAS_PRIVATE_TERMS"] = "synthetic-private-sentinel"
            (root / "Tests" / "test_complete_backup.py").write_text("def test_dummy(): pass")
            cmd = [sys.executable, str(root / "Tests" / "audit_publication.py")]
            safe = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(safe.returncode, 0, safe.stdout + safe.stderr)
            (root / "Tests" / "real-backup.py").write_text("dummy")
            blocked = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("private-file pattern", blocked.stdout + blocked.stderr)

    def test_empty_secret_refuses_release(self):
        result, _ = self.run_audit(private_terms="")
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
