"""Fast, offline checks for Atlas' local data persistence and privacy boundary."""
import json
import os
import re
import select
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]

class LocalAtlasServiceTest(unittest.TestCase):
    def test_only_local_workspace_persists_and_unauthorised_saves_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = {**os.environ, 'ATLAS_HOME': temporary}

            def launch():
                proc = subprocess.Popen([sys.executable, '-u', str(ROOT/'Resources/start.py'), '--no-browser', '--port', '0'],
                                        cwd=ROOT/'Resources', env=env, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True)
                if not select.select([proc.stdout], [], [], 12)[0]:
                    proc.kill()
                    raise AssertionError('Atlas local service did not print its address')
                line = proc.stdout.readline().strip()
                self.assertTrue(line.startswith('Atlas running at http://127.0.0.1:'), line)
                return proc, line.split('at ', 1)[1]

            def stop(proc):
                proc.terminate()
                proc.wait(timeout=5)
                proc.stdout.close()
                proc.stderr.close()

            proc, url = launch()
            try:
                html = urlopen(url, timeout=5).read().decode('utf-8')
                base = urlunsplit((*urlsplit(url)[:2], '/', '', ''))
                with self.assertRaises(HTTPError) as unauthorised_read:
                    urlopen(base, timeout=5)
                self.assertEqual(unauthorised_read.exception.code, 403)
                session = re.search(r'window\.ATLAS_SESSION="([^"]+)"', html)
                self.assertIsNotNone(session)
                data = dict(schemaVersion=1, items=[dict(id='example', title='Local item', related=[])],
                            notes=[dict(id='note', body='A private note')], events=[], stickies=[],
                            direction={}, meta={})
                payload = json.dumps(data).encode()
                with self.assertRaises(HTTPError) as failed:
                    urlopen(Request(base + 'save', payload, method='POST',
                                    headers={'Content-Type':'application/json'}), timeout=5)
                self.assertEqual(failed.exception.code, 403)
                with urlopen(Request(base + 'save', payload, method='POST',
                                     headers={'X-Atlas-Session':session.group(1), 'Content-Type':'application/json'}), timeout=5) as result:
                    self.assertEqual(result.status, 204)
            finally:
                stop(proc)
            with sqlite3.connect(Path(temporary)/'atlas.sqlite3') as db:
                self.assertEqual(db.execute('SELECT count(*) FROM nodes').fetchone()[0], 1)
            self.assertTrue(list((Path(temporary)/'backups').glob('*.sqlite3')))

            proc, url = launch()
            try:
                html = urlopen(url, timeout=5).read().decode('utf-8')
                self.assertIn('A private note', html)
                self.assertIn('Local item', html)
            finally:
                stop(proc)

    def test_release_files_dont_include_user_data(self):
        import zipfile
        required = {'Sources/Atlas.swift','Resources/Atlas.html',
                    'Resources/start.py','Resources/Atlas.icns'}
        with tempfile.TemporaryDirectory() as tmp:
            artifact = Path(tmp)/'atlas-update.zip'
            with zipfile.ZipFile(artifact,'w') as z:
                for f in sorted(required): z.write(ROOT/f, f)
            with zipfile.ZipFile(artifact) as z:
                self.assertEqual(set(z.namelist()), required)
                self.assertNotIn('workspace.json', ' '.join(z.namelist()))

if __name__ == '__main__':
    unittest.main()