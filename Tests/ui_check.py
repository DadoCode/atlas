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
        # Edit times move when the click-through checks edit and restore a record.
        return [p for k, v in original.items() if k != 'updatedAt'
                for p in (missing(v, saved[k], f'{path}.{k}') if k in saved else [f'{path}.{k}'])]
    if isinstance(original, list):
        if not isinstance(saved, list) or len(saved) != len(original):
            return [path]
        return [p for i, (a, b) in enumerate(zip(original, saved)) for p in missing(a, b, f'{path}[{i}]')]
    return [] if original == saved else [path]


async def flows(page):
    """A few everyday clicks. Each returns a problem string when it fails. Test edits use made-up data only."""
    problems = []

    async def check(name, js):
        if not await page.evaluate(js):
            problems.append(f'flow failed: {name}')

    # Task dashboard, per-project tasks, due dates, board view and template checklist.
    await page.evaluate("go('tasks')")
    await check('task page loads with no legacy data', "Array.isArray(data.tasks) && !!document.querySelector('[data-task-new]')")
    await page.click('[data-task-new]')
    await page.fill('#editor input[name=taskTitle]', 'Example follow up')
    await page.select_option('#editor select[name=taskProject]', 'p-site')
    await page.select_option('#editor select[name=taskPriority]', 'High')
    await page.fill('#editor input[name=taskDue]', '2026-12-29')
    await page.click('#editor button[type=submit]')
    await check('task created and linked', "data.tasks.length===1 && data.tasks[0].itemId==='p-site' && data.tasks[0].due==='2026-12-29'")
    await page.evaluate("go('tasks')")
    await page.click('[data-task-view=Board]')
    await check('board groups tasks', "taskView==='Board' && document.querySelectorAll('.task-column').length===3")
    await page.select_option('[data-task-status]', 'In progress')
    await check('task status changes', "data.tasks[0].status === 'In progress'")
    await page.evaluate("showItem('p-site')")
    await check('project shows linked tasks', "document.querySelector('[data-task-edit]')!==null")
    await page.evaluate("window.confirm = () => true; applyTaskTemplate('p-site','research')")
    await check('template adds only project tasks', "data.tasks.length===6 && data.tasks.every(t=>t.itemId==='p-site')")
    await page.evaluate("data.tasks=[]; save()")
    await page.evaluate("go('home')")
    await check('home task summary renders', "document.querySelector('[aria-label=\\\"Upcoming tasks\\\"]') !== null")
    # Note preview escapes HTML and renders local formatting without executing scripts.
    await check('Markdown preview escapes unsafe tags', "previewMarkdown('# Heading\\n<script>bad()</script>').includes('<h1>Heading</h1>') && !previewMarkdown('<img src=x onerror=bad()>').includes('<img')")
    # External calendar events remain in memory and never become workspace records.
    await page.evaluate("calendarMonth='2026-12'; calendarRemoteMonth='2026-12'; calendarRemoteEvents=[{date:'2026-12-28',title:'Synthetic meeting',kind:'External',id:'fake-event',calendar:'Example'}]; renderCalendar()")
    await check('external calendar rendered without saving', "document.querySelector('[data-calendar-external=\\\"Synthetic meeting\\\"]') !== null && !JSON.stringify(data).includes('Synthetic meeting')")
    await page.evaluate("calendarRemoteMonth=''; calendarRemoteEvents=[]")
    # Calendar merges project task deadlines, follow-up dates and milestones.
    await page.evaluate("go('calendar')")
    await check('calendar day grid opens', "page === 'calendar' && !!document.querySelector('.cal-grid')")
    await page.evaluate("calendarMonth = '2026-12'; renderCalendar()")
    await check('month controls work', "document.querySelector('.cal-tools h2')?.textContent?.includes('December')")
    await page.click('[data-calendar-next]')
    await check('next month navigation', "calendarMonth === '2027-01'")
    await page.click('[data-calendar-prev]')
    await check('previous month navigation', "calendarMonth === '2026-12'")
    await page.click('[data-calendar-today]')
    await check('today navigation', "calendarMonth === today().slice(0,7)")
    # A project can be renamed inline without opening an editor.
    await page.evaluate("showItem('p-site')")
    await page.fill('input.project-title-edit', 'Personal website updated')
    await check('inline project rename saves', "itemBy('p-site').title === 'Personal website updated'")
    await page.fill('input.project-title-edit', 'Personal website')
    await page.evaluate("go('home')")
    # Opening a project and going back.
    await page.evaluate("showItem('p-site')")
    await check('project page opens', "page === 'detail' && !!document.querySelector('.project-title')")
    crumb = page.locator('.crumb button').first
    if await crumb.count():
        await crumb.click()
        await check('breadcrumb returns to projects', "page === 'projects'")
    # Existing areas act as navigable Spaces without duplicating records.
    await page.evaluate("go('spaces')")
    await check('space cards reuse existing areas', "document.querySelectorAll('[data-space-open]').length === REGIONS.length")
    await page.click('[data-space-open="tech"]')
    await check('space lists matching projects', "page === 'space' && !!document.querySelector('[data-open=\\\"p-site\\\"]')")
    await check('space can create project in same area', "!!document.querySelector('[data-space-new=\\\"tech\\\"]')")
    await page.locator('.crumb [data-nav="spaces"]').click()
    await check('space breadcrumb returns', "page === 'spaces'")
    # Move a project using the space selector, then undo without losing its notes.
    await page.evaluate("go('space'); spaceRegion = 'tech'; renderSpace()")
    await page.select_option('[data-space-move="p-site"]', 'business')
    await check('moving project changes only its area', "itemBy('p-site').region === 'business' && !!document.querySelector('#undoSpaceMove')")
    await page.click('#undoSpaceMove')
    await check('undo move restores area', "itemBy('p-site').region === 'tech'")
    await page.evaluate("go('spaces')")
    await check('space has draggable project chip', "document.querySelector('[data-space-drag=\\\"p-site\\\"]')?.draggable === true")
    # Projects use compact, searchable rows, preserving status and next action.
    await page.evaluate("go('projects')")
    await check('dense project rows visible', "!!document.querySelector('.project-row[data-open=\"p-site\"]')")
    await page.fill('#projectSearch', 'Write the about page')
    await check('search matches next action', "document.querySelectorAll('.project-row').length === 1 && !!document.querySelector('[data-open=\"p-site\"]')")
    await page.fill('#projectSearch', '')
    await page.select_option('#projectRegion', 'business')
    await check('area filter limits project rows', "document.querySelectorAll('.project-row').length > 0 && [...document.querySelectorAll('.project-row')].every(n => data.items.find(i => i.id === n.dataset.open)?.region === 'business')")
    await page.select_option('#projectRegion', 'All')
    # Custom areas are editable without renaming or deleting existing records.
    await page.evaluate("go('appearance')")
    await page.click('[data-topic-add]')
    await page.fill('#editor input[name=topicName]', 'My own research')
    await page.click('#editor button[type=submit]')
    await check('custom area created', "REGIONS.some(r => r.name === 'My own research') && data.settings.topics.some(r => r.name === 'My own research')")
    await page.click('[data-topic-rename]')
    # Rename the first legacy area; its identifier and assignments stay intact.
    await page.fill('#editor input[name=topicName]', 'Technology & software')
    await page.click('#editor button[type=submit]')
    await check('area rename preserves assignments', "itemBy('p-site').region === 'tech' && regionOf(itemBy('p-site')).name === 'Technology & software'")
    await page.evaluate("REGIONS.find(r => r.id === 'tech').name = 'Technology'; data.settings.topics = REGIONS.map(r => ({...r})); save()")
    # Cross-kind connections appear in the map and can be removed without deleting records.
    await page.evaluate("selected = 'p-site'; go('map')")
    await page.fill('#mapLinkTo', 'Sample Book One [book] book:b-1')
    await page.fill('#mapLinkLabel', 'inspired by')
    await page.click('#mapLink button')
    await check('project can link to book', "data.connections.some(c => c.a === 'p-site' && c.b === 'book:b-1' && c.label === 'inspired by')")
    await check('linked book has node', "!!document.querySelector('[data-map-node=\"book:b-1\"]')")
    await page.evaluate("showItem('p-site')")
    await check('connection shown on project page', "document.querySelector('.project-meta')?.textContent.includes('Sample Book One')")
    await page.evaluate("selectMapNode('book:b-1')")

    await page.click('[data-map-remove="p-site"]')
    await check('cross-kind unlink preserves book', "data.library.some(b => b.id === 'b-1') && !data.connections.some(c => c.a === 'p-site' && c.b === 'book:b-1')")
    # Book topics accept user-defined values while keeping existing book metadata.
    await page.evaluate("go('library')")
    await check("books start collapsed", "document.querySelector('.topic-collapse')?.open === false")
    await page.locator('details:has([data-book-topic="b-1"]) > summary').click()
    await page.click('[data-book-topic="b-1"]')
    await page.fill('#editor input[name=topic]', 'Environmental history')
    await page.click('#editor button[type=submit]')
    await check('custom book topic saved', "data.library.find(b => b.id === 'b-1').category === 'Environmental history'")
    await page.evaluate("data.library.find(b => b.id === 'b-1').category = 'Philosophy & religion'; save()")
    # Project workspace links can be added without opening the full editor.
    await page.evaluate("showItem('p-site')")
    await page.fill('[data-resource-form="p-site"] input[name="url"]', 'https://example.org/atlas-resource')
    await page.locator('[data-resource-form="p-site"] button[type="submit"]').click()
    await check('resource saved in project', "itemBy('p-site').links.includes('https://example.org/atlas-resource')")
    await page.evaluate("itemBy('p-site').links = itemBy('p-site').links.filter(url => url !== 'https://example.org/atlas-resource'); save()")
    # Archiving hides an entry from active Spaces but allows restoration.
    await page.click('[data-item-archive="p-site"]')
    await check('project archived', "itemBy('p-site').archived === true")
    await page.evaluate("go('projects'); filter = 'Archived'; renderItems('project')")
    await check('archived filter shows entry', "!!document.querySelector('[data-open=\\\"p-site\\\"]')")
    await page.evaluate("showItem('p-site')")
    await page.click('[data-item-archive="p-site"]')
    await check('restored project retained', "itemBy('p-site').archived === false")
    # Attachments stay local and are accessible from their owning project.
    await page.evaluate("showItem('p-site')")
    await check('project attachment chooser exists', "!!document.querySelector('[data-attachment-file=\\\"p-site\\\"]')")
    await page.evaluate("itemBy('p-site').mailRefs=[{id:'example-thread',subject:'Example interview email',createdAt:'2026-12-01'}]; renderDetail()")
    await check('related mail appears in project', "!!document.querySelector('[data-mail-thread=\\\"example-thread\\\"]')")
    await page.evaluate("itemBy('p-site').mailRefs=[]; save()")
    await page.evaluate("go('mail')")
    await page.wait_for_timeout(300)
    await check('unconnected email bridge offers setup', "!!document.querySelector('#mailConnectForm')")
    # Search across books, TV, bookmarks, and project notes.
    await page.evaluate("query = 'Sample Book One'; render()")
    await check('universal search finds books', "document.querySelector('[data-extra-edit=\\\"library:b-1\\\"]') !== null")
    await page.evaluate("query = 'Sample Show'; render()")
    await check('universal search finds TV', "document.querySelector('[data-media-edit=\\\"m-1\\\"]') !== null")
    await page.evaluate("query = ''; go('notes')")
    await check('notebook notes have direct project selector', "document.querySelector('[data-note-project]') !== null")
    # TV genres are editable without changing playback progress or existing IDs.
    await page.evaluate("go('media')")
    await check('uncategorised TV remains accessible', "!!document.querySelector('[data-media-genre=\\\"m-1\\\"]')")
    await page.locator('details:has([data-media-genre="m-1"]) > summary').click()
    await page.select_option('[data-media-genre="m-1"]', 'Comedy')
    await check('genre saved', "data.media.find(m => m.id === 'm-1').category === 'Comedy' && data.media.find(m => m.id === 'm-1').body === 'S2 E4'")
    await page.click('[data-media-status="Continue"]')
    await check('continue filter', "mediaStatus === 'Continue' && document.querySelectorAll('[data-media-genre]').length === 1")
    await page.evaluate("delete data.media.find(m => m.id === 'm-1').category; mediaStatus = 'All'; save()")
    # Clicking a map node keeps the neural map and shows the node.
    await page.evaluate("go('map')")
    node = page.locator('[data-map-node="p-site"] circle.core')
    if await node.count():
        await node.click(force=True)
        await check('map node selects in place', "page === 'map' && selected === 'p-site' && !!document.querySelector('#mapSvg')")
    # Adding a checklist item to a sticky note saves it.
    await page.evaluate("go('sticky')")
    add = page.locator('[data-paper="s-1"] [data-paper-add]')
    if await add.count():
        await add.click()
        await page.keyboard.type('Flow test task')
        await page.wait_for_timeout(300)
        await check('sticky task typed and kept', "data.stickies.find(n => n.id === 's-1').tasks.some(t => t.text === 'Flow test task')")
        await page.evaluate("(() => { const n = data.stickies.find(n => n.id === 's-1'); n.tasks = n.tasks.filter(t => t.text !== 'Flow test task'); save(); })()")
    # Command bar: open with the keyboard, find a project, open it.
    await page.evaluate("go('home')")
    await page.keyboard.press('Meta+k')
    await page.keyboard.type('Reading tracker')
    await page.wait_for_timeout(200)
    await page.keyboard.press('Enter')
    await check('command bar opens a project', "page === 'detail' && selected === 'p-reader'")
    # Home "Check up on": add, then mark done.
    await page.evaluate("go('home')")
    form = page.locator('#checkAdd')
    if await form.count():
        await page.fill('#checkAdd input[name=what]', 'Flow test reply')
        await page.select_option('#checkAdd select[name=itemId]', 'p-site')
        await page.click('#checkAdd button')
        await check('follow-up linked to project', "data.checkups.some(c => c.what === 'Flow test reply' && c.itemId === 'p-site')")
        await check('check-up added', "data.checkups.some(c => c.what === 'Flow test reply' && !c.done)")
        cid = await page.evaluate("data.checkups.find(c => c.what === 'Flow test reply').id")
        await page.click(f'[data-check-done="{cid}"]')
        await check('check-up marked done', "data.checkups.find(c => c.what === 'Flow test reply').done === true")
        await check('completed follow-up shown', "!!document.querySelector('.check-history [data-check-restore]')")
        await page.click('.check-history summary')
        await page.click(f'[data-check-restore="{cid}"]')
        await check('completed follow-up reopened', "data.checkups.find(c => c.what === 'Flow test reply').done === false")

        await page.evaluate("data.checkups = data.checkups.filter(c => c.what !== 'Flow test reply'); save()")
    # Linking two items from the map saves a real link.
    await page.evaluate("selected = ''; go('map'); selectMapNode('p-garden')")
    if await page.locator('#mapLinkTo').count():
        await page.fill('#mapLinkTo', 'Typography')
        await page.click('#mapLink button')
        await check('map link saved', "itemBy('p-garden').related.includes('i-type')")
        await page.evaluate("itemBy('p-garden').related = []; save()")
    # Universal search also includes tasks and waiting-on replies.
    await page.evaluate("data.tasks.push({id:'search-task',title:'Search-only follow-up task',itemId:'p-site',status:'To do',priority:'Normal',due:'',createdAt:now(),updatedAt:now()}); query='Search-only follow-up task'; render()")
    await check('universal search finds linked tasks', "!!document.querySelector('[data-task-edit=\\\"search-task\\\"]')")
    await page.evaluate("data.tasks = data.tasks.filter(t => t.id !== 'search-task'); query=''; save()")
    # Native/import JSON path must not replace user records without a complete backup.
    await page.evaluate("window.confirm = () => true")
    await page.evaluate("window.__oldFetch = window.fetch; window.fetch = (...args) => String(args[0]) === '/backup/create' ? Promise.resolve({ok:false}) : window.__oldFetch(...args)")
    rejected = await page.evaluate("""async () => {
      const before = itemBy('p-site').title;
      const incoming = structuredClone(data);
      incoming.items.find(x => x.id === 'p-site').title = 'Should never overwrite without a backup';
      const imported = await window.atlasImportData(JSON.stringify(incoming));
      return !imported && itemBy('p-site').title === before;
    }""")
    if not rejected:
        problems.append('flow failed: rejected import after backup error')
    await page.evaluate("window.fetch = window.__oldFetch; delete window.__oldFetch")
    accepted = await page.evaluate("""async () => {
      const incoming = structuredClone(data);
      const ok = await window.atlasImportData(JSON.stringify(incoming));
      return {ok, message: document.querySelector('#toast')?.textContent || '', hasSession: !!window.ATLAS_SESSION};
    }""")
    if not accepted['ok']:
        problems.append('flow failed: verified backup before successful import: ' + repr(accepted))
    await page.evaluate("go('home')")
    await page.wait_for_timeout(300)
    return problems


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
                    page.on('response', lambda response: problems.append(f'http error {response.status}: {response.url}') if response.status >= 400 else None)
                    # Record the JS/CSS initiator of unexpected local resource requests.
                    cdp = await page.context.new_cdp_session(page)
                    await cdp.send('Network.enable')
                    cdp.on('Network.requestWillBeSent', lambda event: problems.append('unexpected /null request initiator: ' + repr(event.get('initiator', {}))[:900]) if event.get('request', {}).get('url', '').endswith('/null') else None)
                    await page.goto(url)
                    await page.wait_for_timeout(500)
                    pages = await page.evaluate("typeof PAGE_IDS !== 'undefined' ? PAGE_IDS : NAV.map(n => n[0])")
                    for name in pages:
                        await page.evaluate('id => go(id)', name)
                        await page.wait_for_timeout(250)
                        await page.screenshot(path=str(out / f'{scheme}-{name}.png'), full_page=True)
                    await page.evaluate("() => go('home')")
                    await page.wait_for_timeout(500)
                    if scheme == 'light':
                        problems += await flows(page)
                    await page.close()
                await browser.close()
        finally:
            stop(proc)
        with sqlite3.connect(home / 'atlas.sqlite3') as db:
            saved = json.loads(db.execute('SELECT payload FROM workspace WHERE id=1').fetchone()[0])
        # A successful browser-driven JSON import must leave a complete backup on disk.
        backups = list((home / 'backups').glob('atlas-complete-*.zip'))
        if not backups:
            problems.append('import did not create its required complete backup')
        else:
            import zipfile
            with zipfile.ZipFile(backups[-1]) as archive:
                if archive.testzip() is not None or 'atlas.sqlite3' not in archive.namelist():
                    problems.append('import backup archive is corrupt')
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
