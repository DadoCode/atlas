"""Verify full Atlas backups include SQLite, attachments and wallpaper but never tokens."""
import json
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from urllib.parse import urlsplit,urlunsplit
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_workspace_roundtrip import launch,stop,served_data
class CompleteBackupTest(unittest.TestCase):
    def test_complete_backup_is_private_and_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            home=Path(temp)
            proc,url=launch(home)
            try:
                _,token=served_data(url)
                base=urlunsplit((*urlsplit(url)[:2], '/', '', ''))
                attachments=home/'attachments'
                attachments.mkdir(exist_ok=True)
                (attachments/'deadbeef000000000000000000000000-example.txt').write_text('Example synthetic document')
                (home/'wallpaper.bin').write_bytes(b'fake wallpaper for backup test')
                (home/'mail-bridge.json').write_text('SECRET SHOULD NOT BE BACKED UP')
                with self.assertRaises(HTTPError) as unauthorised:
                    urlopen(Request(base+'backup/create',method='POST'),timeout=6)
                self.assertEqual(unauthorised.exception.code,403)
                with urlopen(Request(base+'backup/create',method='POST',headers={'X-Atlas-Session':token}),timeout=12) as response:
                    details=json.load(response)
                archive=home/'backups'/details['file']
                self.assertTrue(archive.exists())
                self.assertEqual(stat.S_IMODE(archive.stat().st_mode),0o600)
                self.assertEqual(stat.S_IMODE(archive.parent.stat().st_mode),0o700)
                with zipfile.ZipFile(archive) as zipfile_obj:
                    self.assertIsNone(zipfile_obj.testzip())
                    self.assertIn('atlas.sqlite3',zipfile_obj.namelist())
                    self.assertIn('wallpaper.bin',zipfile_obj.namelist())
                    self.assertEqual(zipfile_obj.read('attachments/deadbeef000000000000000000000000-example.txt'),b'Example synthetic document')
                    self.assertFalse(any('mail-bridge' in path for path in zipfile_obj.namelist()))
                    extracted=home/'copy.sqlite3'
                    extracted.write_bytes(zipfile_obj.read('atlas.sqlite3'))
                with sqlite3.connect(extracted) as db:
                    self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            finally:
                stop(proc)
if __name__=='__main__':unittest.main()
