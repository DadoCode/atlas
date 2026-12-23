"""Attachment storage tests: local-only, private, bounded and authenticated."""
import json
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlsplit,urlunsplit

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_workspace_roundtrip import launch,stop,served_data

class TestPrivateAttachments(unittest.TestCase):
    def test_private_upload_download_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            proc,url=launch(home)
            try:
                _,token=served_data(url)
                base=urlunsplit((*urlsplit(url)[:2], '/', '', ''))
                payload=b'Example project CV only; no real personal data.'
                with self.assertRaises(HTTPError) as forbidden:
                    urlopen(Request(base+'attachment',data=payload,method='POST',
                        headers={'X-Atlas-Filename':'example.pdf'}))
                self.assertEqual(forbidden.exception.code,403)
                with urlopen(Request(base+'attachment',data=payload,method='POST',
                    headers={'X-Atlas-Session':token,
                             'X-Atlas-Filename':'..%2F..%2Fexample.pdf',
                             'Content-Type':'application/octet-stream'})) as r:
                    stored=json.load(r)
                self.assertRegex(stored['id'],r'^[0-9a-f]{32}$')
                self.assertEqual(stored['name'],'example.pdf')
                directory=home/'attachments'
                self.assertEqual(stat.S_IMODE(directory.stat().st_mode),0o700)
                saved=next(directory.iterdir())
                self.assertEqual(stat.S_IMODE(saved.stat().st_mode),0o600)
                self.assertEqual(saved.read_bytes(),payload)
                with urlopen(Request(base+'attachment/'+stored['id'],
                                     headers={'X-Atlas-Session':token})) as r:
                    self.assertEqual(r.read(),payload)
                with self.assertRaises(HTTPError) as bad:
                    urlopen(Request(base+'attachment/not-a-real-id',
                                     headers={'X-Atlas-Session':token}))
                self.assertEqual(bad.exception.code,404)
                with urlopen(Request(base+'attachment/'+stored['id'],method='DELETE',
                                     headers={'X-Atlas-Session':token})) as r:
                    self.assertEqual(r.status,204)
                self.assertFalse(saved.exists())
            finally:stop(proc)

if __name__ == '__main__':unittest.main()
