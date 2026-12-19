"""Developer check of the interface with made-up data (not run in CI).

Opens Atlas in a headless browser with Tests/fixtures/sample-data.json, visits every page,
saves a screenshot of each, fails on any page error, and confirms that nothing in the sample
data was lost after the interface saved it back.

Usage: python3 Tests/ui_check.py OUTPUT_DIR [--chrome PATH]
Needs: pip install playwright (and Chrome or `python3 -m playwright install chromium`).
"""
import argparse
import asyncio
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspace_roundtrip import SAMPLE, launch, stop  # noqa: E402


def missing(original, saved, path='$'):
    """Every value in the original must still be in the saved data (defaults may be added)."""
    if isinstance(original, dict):
        if not isinstance(saved, dict):
            return [path]
        return [p for k, v in original.items() for p in (missing(v, saved[k], f'{path}.{k}') if k in saved else [f'{path}.{k}'])]
    if isinstance(original, list):
        if not isinstance(saved, list) or len(saved) != len(original):
            return [path]
        return [p for i, (a, b) in enumerate(zip(original, saved)) for p in missing(a, b, f'{path}[{i}]')]
    return [] if original == saved else [path]


async def run(out, chrome):
    from playwright.async_api import async_playwright
    out.mkdir(parents=True, exist_ok=True)
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        shutil.copy(SAMPLE, home / 'workspace.json')
        proc, url = launch(home)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(**({'executable_path': chrome} if chrome else {}))
                for scheme in ('light', 'dark'):
                    page = await browser.new_page(viewport={'width': 1440, 'height': 900}, color_scheme=scheme)
                    page.on('pageerror', lambda e: problems.append(f'page error: {e}'))
                    page.on('console', lambda m: problems.append(f'console {m.type}: {m.text}') if m.type == 'error' else None)
                    await page.goto(url)
                    await page.wait_for_timeout(500)
                    pages = await page.evaluate('NAV.map(n => n[0])')
                    for name in pages:
                        await page.evaluate('id => go(id)', name)
                        await page.wait_for_timeout(250)
                        await page.screenshot(path=str(out / f'{scheme}-{name}.png'), full_page=True)
                    await page.evaluate("() => go(NAV[0][0])")
                    await page.wait_for_timeout(500)
                    await page.close()
                await browser.close()
        finally:
            stop(proc)
        with sqlite3.connect(home / 'atlas.sqlite3') as db:
            saved = json.loads(db.execute('SELECT payload FROM workspace WHERE id=1').fetchone()[0])
    lost = missing(json.loads(SAMPLE.read_text(encoding='utf-8')), saved)
    problems += [f'lost or changed after save: {p}' for p in lost]
    return pages, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out', type=Path)
    ap.add_argument('--chrome')
    a = ap.parse_args()
    pages, problems = asyncio.run(run(a.out, a.chrome))
    print('Pages checked:', ', '.join(pages))
    for p in problems:
        print('PROBLEM', p)
    print('OK' if not problems else f'{len(problems)} problem(s)')
    sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main()
