"""Security regression tests for the authenticated local Atlas UI and wallpaper store."""
import base64
import json
import re
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from test_workspace_roundtrip import launch, stop

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLytQAAAABJRU5ErkJggg=="
)


class SecurityBoundaryTest(unittest.TestCase):
    def test_private_page_and_wallpaper_require_authorisation(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            proc, url = launch(home)
            try:
                parsed = urlsplit(url)
                base = urlunsplit((parsed.scheme, parsed.netloc, '/', '', ''))
                for untrusted in (base, base + '?access=wrong', base + '?access=wrong&access=extra'):
                    with self.subTest(untrusted=untrusted), self.assertRaises(HTTPError) as failed:
                        urlopen(untrusted, timeout=5)
                    self.assertEqual(failed.exception.code, 403)

                with urlopen(url, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                    html = response.read().decode('utf-8')
                    self.assertIn('Referrer-Policy', response.headers)
                match = re.search(r'window\.ATLAS_SESSION="([^"]+)"', html)
                self.assertIsNotNone(match)
                token = match.group(1)
                self.assertTrue(token)

                with self.assertRaises(HTTPError) as failed:
                    urlopen(base + 'wallpaper', timeout=5)
                self.assertEqual(failed.exception.code, 403)

                bad = Request(base + 'wallpaper', b'not an image', method='PUT',
                              headers={'X-Atlas-Session': token, 'Content-Type': 'image/png'})
                with self.assertRaises(HTTPError) as failed:
                    urlopen(bad, timeout=5)
                self.assertEqual(failed.exception.code, 400)
                self.assertFalse((home / 'wallpaper.bin').exists())

                put = Request(base + 'wallpaper', PNG, method='PUT',
                              headers={'X-Atlas-Session': token, 'Content-Type': 'image/png'})
                with urlopen(put, timeout=5) as response:
                    self.assertEqual(response.status, 204)
                with urlopen(Request(base + 'wallpaper', headers={'X-Atlas-Session': token}), timeout=5) as response:
                    self.assertEqual(response.headers.get('Content-Type'), 'image/png')
                    self.assertEqual(response.read(), PNG)

                # A save should not overwrite the wallpaper or alter workspace contents.
                workspace = dict(schemaVersion=1, items=[], notes=[], events=[], stickies=[], meta={})
                with urlopen(Request(base + 'save', json.dumps(workspace).encode(), method='POST',
                                     headers={'X-Atlas-Session': token, 'Content-Type': 'application/json'}), timeout=5) as response:
                    self.assertEqual(response.status, 204)
            finally:
                stop(proc)

            self.assertEqual((home / 'wallpaper.bin').read_bytes(), PNG)
            proc2, url2 = launch(home)
            try:
                parsed2 = urlsplit(url2)
                base2 = urlunsplit((parsed2.scheme, parsed2.netloc, '/', '', ''))
                with self.assertRaises(HTTPError) as stale:
                    urlopen(Request(base2 + 'wallpaper', headers={'X-Atlas-Session': token}), timeout=5)
                self.assertEqual(stale.exception.code, 403)
                html2 = urlopen(url2, timeout=5).read().decode('utf-8')
                token2 = re.search(r'window\.ATLAS_SESSION="([^"]+)"', html2).group(1)
                self.assertNotEqual(token, token2)
                with urlopen(Request(base2 + 'wallpaper', headers={'X-Atlas-Session': token2}), timeout=5) as response:
                    self.assertEqual(response.read(), PNG)
                with urlopen(Request(base2 + 'wallpaper', method='DELETE',
                                     headers={'X-Atlas-Session': token2}), timeout=5) as response:
                    self.assertEqual(response.status, 204)
                self.assertFalse((home / 'wallpaper.bin').exists())
            finally:
                stop(proc2)


if __name__ == '__main__':
    unittest.main()
