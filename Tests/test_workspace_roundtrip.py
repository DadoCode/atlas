"""Upgrade safety net: a full made-up workspace must survive load, save and restart unchanged.

Runs offline in CI. The sample data in fixtures/sample-data.json is invented and covers
every section Atlas stores (projects, interests, ideas, notes, history, sticky notes,
bookmarks, library, media, widgets, direction and meta).
"""
import json
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / 'Tests' / 'fixtures' / 'sample-data.json'


def launch(home):
    env = {**os.environ, 'ATLAS_HOME': str(home)}
    proc = subprocess.Popen([sys.executable, '-u', str(ROOT / 'Resources/start.py'), '--no-browser', '--port', '0'],
                            cwd=ROOT / 'Resources', env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    if not select.select([proc.stdout], [], [], 12)[0]:
        proc.kill()
        raise AssertionError('Atlas local service did not print its address')
    line = proc.stdout.readline().strip()
    if not line.startswith('Atlas running at http://127.0.0.1:'):
        proc.kill()
        raise AssertionError(line or proc.stderr.read())
    return proc, line.split('at ', 1)[1]


def stop(proc):
    proc.terminate()
    proc.wait(timeout=5)
    proc.stdout.close()
    proc.stderr.close()


def served_data(url):
    html = urlopen(url, timeout=5).read().decode('utf-8')
    data = re.search(r'window\.ATLAS_LOCAL_DATA=(.*?);window\.ATLAS_SESSION="([^"]+)"', html)
    assert data, 'Workspace not embedded in page'
    return json.loads(data.group(1)), data.group(2)


class WorkspaceRoundTripTest(unittest.TestCase):
    def test_sample_workspace_survives_load_save_restart(self):
        sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # A first run imports a legacy workspace file, as real installs did.
            shutil.copy(SAMPLE, home / 'workspace.json')
            proc, url = launch(home)
            try:
                first, token = served_data(url)
                base = urlunsplit((*urlsplit(url)[:2], '/', '', ''))
                self.assertEqual(first, sample)
                with urlopen(Request(base + 'save', json.dumps(first).encode(), method='POST',
                                     headers={'X-Atlas-Session': token,
                                              'Content-Type': 'application/json'}), timeout=5) as r:
                    self.assertEqual(r.status, 204)
            finally:
                stop(proc)

            proc, url = launch(home)
            try:
                second, _ = served_data(url)
            finally:
                stop(proc)
            self.assertEqual(second, sample)

            with sqlite3.connect(home / 'atlas.sqlite3') as db:
                self.assertEqual(db.execute('SELECT count(*) FROM nodes').fetchone()[0], len(sample['items']))
                ids = {i['id'] for i in sample['items']}
                # The graph table only keeps links between items; other links stay in the workspace data.
                links = {(i['id'], t) for i in sample['items'] for t in i['related'] if t in ids}
                self.assertEqual(set(db.execute('SELECT source, target FROM edges').fetchall()), links)
            self.assertTrue(list((home / 'backups').glob('*.sqlite3')))

    def test_sample_data_is_made_up(self):
        text = SAMPLE.read_text(encoding='utf-8').lower()
        self.assertIn('made-up test data', text)
        for url in re.findall(r'https?://[^"\s]+', text):
            self.assertRegex(url, r'^https://example\.(com|org|net)/')


if __name__ == '__main__':
    unittest.main()
