from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import json, secrets, webbrowser, os, sqlite3, datetime, argparse, fcntl, sys, shutil
from urllib.parse import urlsplit, parse_qs, unquote
import re, mimetypes
import zipfile, tempfile, shutil
root=Path(__file__).resolve().parent
parser=argparse.ArgumentParser();parser.add_argument('--no-browser',action='store_true');parser.add_argument('--port',type=int,default=8765);args=parser.parse_args()
os.umask(0o077)
home=Path(os.environ.get('ATLAS_HOME',str(Path.home()/'.atlas')));home.mkdir(mode=0o700,parents=True,exist_ok=True)
# Keep two Atlas instances from writing the same local SQLite database.
lock=(home/'atlas.lock').open('a+')
try: fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError: print('Another Atlas instance is already running.', file=sys.stderr, flush=True);sys.exit(2)
conn=sqlite3.connect(home/'atlas.sqlite3');conn.execute('CREATE TABLE IF NOT EXISTS workspace (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)');conn.execute('CREATE TABLE IF NOT EXISTS nodes (id TEXT PRIMARY KEY, title TEXT NOT NULL, category TEXT, kind TEXT)');conn.execute('CREATE TABLE IF NOT EXISTS edges (source TEXT, target TEXT, PRIMARY KEY(source,target))')
def validate(d):
 if not isinstance(d,dict) or d.get('schemaVersion')!=1: raise ValueError('Invalid schema')
 for k in ('items','notes','events'):
  if not isinstance(d.get(k),list): raise ValueError(k)
 ids=set()
 for i in d['items']:
  if not isinstance(i,dict) or not isinstance(i.get('id'),str) or i['id'] in ids or not isinstance(i.get('title'),str): raise ValueError('Invalid node')
  ids.add(i['id'])
 return d
def store(d):
 validate(d); ids={i['id'] for i in d['items']}
 with conn:
  conn.execute('INSERT OR REPLACE INTO workspace VALUES (1,?)',(json.dumps(d,ensure_ascii=False),));conn.execute('DELETE FROM edges');conn.execute('DELETE FROM nodes')
  conn.executemany('INSERT INTO nodes VALUES (?,?,?,?)',[(i['id'],i['title'],i.get('region'),i.get('type')) for i in d['items']]);conn.executemany('INSERT OR IGNORE INTO edges VALUES (?,?)',[(i['id'],t) for i in d['items'] for t in i.get('related',[]) if isinstance(t,str) and t in ids and t!=i['id']])
def load(): return json.loads(conn.execute('SELECT payload FROM workspace WHERE id=1').fetchone()[0])
if not conn.execute('SELECT 1 FROM workspace').fetchone():
 legacy=home/'workspace.json';starter=root/'workspace.json';source=legacy if legacy.exists() else starter
 store(json.loads(source.read_text()) if source.exists() else dict(schemaVersion=1,items=[],notes=[],events=[],stickies=[],direction={},meta={}))
backups=home/'backups';backups.mkdir(exist_ok=True);backup=backups/(datetime.date.today().isoformat()+'.sqlite3')
if not backup.exists():
 with sqlite3.connect(backup) as dest: conn.backup(dest)
# Wallpaper is intentionally outside SQLite; make a private, dated companion copy.
wallpaper_source=home/'wallpaper.bin'
wallpaper_backup=backups/(datetime.date.today().isoformat()+'.wallpaper.bin')
if wallpaper_source.is_file() and not wallpaper_backup.exists():
 shutil.copyfile(wallpaper_source,wallpaper_backup)
 os.chmod(wallpaper_backup,0o600)
token=secrets.token_urlsafe(32)
wallpaper=home/'wallpaper.bin'
attachments_dir=home/'attachments';attachments_dir.mkdir(mode=0o700,exist_ok=True)
def create_complete_backup():
 # Copy live SQLite transactionally; never zip a live DB file.
 destination=home/'backups'
 destination.mkdir(mode=0o700,exist_ok=True)
 stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d-%H%M%S')
 final=destination/('atlas-complete-'+stamp+'-'+secrets.token_hex(3)+'.zip')
 partial=final.with_suffix('.partial')
 with tempfile.TemporaryDirectory(prefix='atlas-snapshot-',dir=home) as temporary:
  snapshot=Path(temporary)/'atlas.sqlite3'
  with sqlite3.connect(snapshot) as dest:
   conn.backup(dest)
   if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise OSError('Database integrity check failed')
  with partial.open('xb') as output:
   os.fchmod(output.fileno(),0o600)
   with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
    archive.write(snapshot,'atlas.sqlite3')
    if wallpaper.is_file() and not wallpaper.is_symlink(): archive.write(wallpaper,'wallpaper.bin')
    count=0
    for attached in attachments_dir.iterdir():
     if not attached.is_file() or attached.is_symlink(): continue
     count+=1
     if count>10000: raise OSError('Too many attachments')
     archive.write(attached,'attachments/'+attached.name)
 try:
  with zipfile.ZipFile(partial) as test:
   bad=test.testzip()
   if bad: raise OSError('Backup verification failed')
 except Exception:
  partial.unlink(missing_ok=True)
  raise
 os.replace(partial,final)
 return {'file':final.name,'size':final.stat().st_size,'path':str(final)}

def valid_wallpaper(content, mime):
 return ((mime=='image/png' and content.startswith(b'\x89PNG\r\n\x1a\n')) or
         (mime=='image/jpeg' and content.startswith(b'\xff\xd8\xff')) or
         (mime=='image/webp' and content[:4]==b'RIFF' and content[8:12]==b'WEBP'))
def wallpaper_mime(content):
 for typ in ('image/png','image/jpeg','image/webp'):
  if valid_wallpaper(content, typ): return typ
 return None
"""Optional read-only local Mailspring MCP bridge. No cloud proxy or OAuth tokens in Atlas workspace.
User enables Mailspring's own local MCP server and supplies its localhost port/token.
Mailspring handles Gmail / Outlook authentication. Atlas cannot access mail otherwise.
"""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

ALLOWED_MAIL_TOOLS = frozenset(('list_accounts','list_folders','list_threads','search_mail','get_thread','get_message','reply_to_thread','list_calendars','list_events'))
MAX_RESPONSE = 2_000_000
class MailBridgeError(Exception):
    pass

def _request(port, token, method, params=None, sid=None, notification=False):
    payload = {'jsonrpc':'2.0','method':method}
    if not notification:
        payload['id']=int.from_bytes(os.urandom(4),'big')
    if params is not None:
        payload['params']=params
    headers = {
        'Authorization':'Bearer '+token,
        'Accept':'application/json, text/event-stream',
        'Content-Type':'application/json',
        'MCP-Protocol-Version':'2025-06-18',
    }
    if sid: headers['Mcp-Session-Id']=sid
    req=Request(f'http://127.0.0.1:{port}/mcp',data=json.dumps(payload).encode(),headers=headers,method='POST')
    try:
        with urlopen(req,timeout=30) as res:
            text=res.read(MAX_RESPONSE+1)
            if len(text)>MAX_RESPONSE: raise MailBridgeError('Mail response is too large.')
            next_sid=res.headers.get('Mcp-Session-Id') or sid
            content_type=res.headers.get('Content-Type','')
    except (HTTPError,URLError,TimeoutError,OSError) as exc:
        raise MailBridgeError('Mailspring is unavailable. Check that its MCP Server is running and the token matches.') from exc
    if notification or not text: return {},next_sid
    try:
        if 'text/event-stream' in content_type:
            lines=text.decode('utf-8').splitlines()
            values=[json.loads(line[5:].strip()) for line in lines if line.startswith('data:') and line[5:].strip().startswith('{')]
            response=next((v for v in reversed(values) if 'result' in v or 'error' in v),None)
            if response is None: raise ValueError('Missing MCP result')
        else: response=json.loads(text)
        if 'error' in response: raise MailBridgeError('Mailspring rejected the request.')
        return response.get('result',{}),next_sid
    except (UnicodeError,ValueError,TypeError,KeyError) as exc:
        raise MailBridgeError('Unexpected response from Mailspring.') from exc

def call(port,token,name,args=None):
    if name not in ALLOWED_MAIL_TOOLS: raise MailBridgeError('This mail action is not allowed.')
    init,sid=_request(port,token,'initialize',{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'Atlas local workspace','version':'0.9.0'}})
    if not init: raise MailBridgeError('Mailspring did not initialize.')
    _request(port,token,'notifications/initialized',sid=sid,notification=True)
    tools,_=_request(port,token,'tools/list',sid=sid)
    offered={t.get('name'):t for t in tools.get('tools',[]) if isinstance(t,dict)}
    if name not in offered: raise MailBridgeError('Mailspring does not expose '+name+'.')
    params=dict(args or {})
    if name=='search_mail':
        schema=offered[name].get('inputSchema') or {}
        props=schema.get('properties',{})
        term=str(params.pop('query','')).strip()[:300]
        field=next((x for x in ('query','search','q','text') if x in props),'query')
        params={field:term}
    elif name in ('list_accounts','list_folders','list_threads','list_calendars'):
        params={}
    elif name in ('get_thread','get_message'):
        # Caller must explicitly select an ID. Never accept arbitrary tool arguments.
        identifier=str(params.get('id','')).strip()[:200]
        if not identifier: raise MailBridgeError('Choose an email first.')
        props=(offered[name].get('inputSchema') or {}).get('properties',{})
        field=next((x for x in ('id','threadId','thread_id','messageId','message_id') if x in props),'id')
        params={field:identifier}
    if name=='list_events':
        calendar=str(params.get('calendarId','')).strip()[:200]
        start=str(params.get('start',''))[:10]
        end=str(params.get('end',''))[:10]
        if not calendar or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',start) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',end) or start>=end:
            raise MailBridgeError('Choose a valid calendar and date range.')
        params={'calendarId':calendar,'start':start,'end':end}
    if name=='reply_to_thread':
        thread=str(params.get('threadId','')).strip()[:200]
        body=str(params.get('body','')).strip()
        if not thread or not body or len(body)>20000: raise MailBridgeError('Choose a thread and write a reply under 20,000 characters.')
        params={'threadId':thread,'body':body,'type':'reply'}
    result,_=_request(port,token,'tools/call',{'name':name,'arguments':params},sid=sid)
    if result.get('isError'): raise MailBridgeError('Mailspring refused the request. For drafts, select Organize & Draft access in Mailspring.')
    return result

def config_path(home):
    return Path(home)/'mail-bridge.json'

def load_config(home):
    path=config_path(home)
    if not path.exists(): return None
    obj=json.loads(path.read_text())
    return obj if isinstance(obj,dict) and 1024<=int(obj.get('port',0))<=65535 and obj.get('token') else None

def configure(home,port,token):
    port=int(port)
    if not 1024<=port<=65535 or not isinstance(token,str) or not 16<=len(token)<=512 or '\n' in token or '\r' in token:
        raise MailBridgeError('Invalid local port or token.')
    # Validate before writing credentials.
    call(port,token,'list_accounts')
    target=config_path(home)
    tmp=target.with_suffix('.new')
    try:
        with tmp.open('w') as f:
            os.fchmod(f.fileno(),0o600)
            json.dump({'port':port,'token':token},f)
        os.replace(tmp,target)
    finally: tmp.unlink(missing_ok=True)
    return {'connected':True,'port':port}

def read(home,name,args=None):
    config=load_config(home)
    if not config: raise MailBridgeError('Connect Mailspring in Mail settings first.')
    return call(config['port'],config['token'],name,args)


class Handler(BaseHTTPRequestHandler):
 def allowed(self): return self.headers.get('Host')==f'127.0.0.1:{server.server_port}'
 def authorise(self): return self.allowed() and secrets.compare_digest(self.headers.get('X-Atlas-Session',''),token)
 def json_response(self,obj):
  out=json.dumps(obj,ensure_ascii=True).encode('utf-8')
  self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8')
  self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
  self.end_headers();self.wfile.write(out)
 def json_body(self,limit=4096):
  n=int(self.headers.get('Content-Length','0'))
  if not 0<n<=limit: raise ValueError('Invalid request size')
  return json.loads(self.rfile.read(n))
 def attachment_file(self,identifier):
  if not re.fullmatch(r'[a-f0-9]{32}',identifier): return None
  matches=list(attachments_dir.glob(identifier+'-*'))
  return matches[0] if len(matches)==1 and matches[0].is_file() and not matches[0].is_symlink() else None
 def do_GET(self):
  parsed=urlsplit(self.path)
  if parsed.path.startswith('/attachment/'):
   if not self.authorise(): self.send_error(403);return
   found=self.attachment_file(parsed.path.split('/')[-1])
   if not found: self.send_error(404);return
   data=found.read_bytes()
   self.send_response(200);self.send_header('Content-Type','application/octet-stream')
   self.send_header('Content-Length',str(len(data)))
   self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
   self.end_headers();self.wfile.write(data);return
  if parsed.path=='/mail/status':
   if not self.authorise(): self.send_error(403);return
   conf=load_config(home)
   return self.json_response({'connected':bool(conf),'port':conf['port'] if conf else 2587})

  if parsed.path=='/wallpaper':
   if not self.authorise(): self.send_error(403);return
   if not wallpaper.exists(): self.send_response(204);self.send_header('Cache-Control','no-store');self.end_headers();return
   data=wallpaper.read_bytes()
   mime=wallpaper_mime(data)
   if not mime: self.send_error(415);return
   self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data);return
  access=parse_qs(parsed.query).get('access',[])
  if not self.allowed() or parsed.path!='/' or len(access)!=1 or not secrets.compare_digest(access[0],token):
   self.send_error(403);return
  payload=json.dumps(load(),ensure_ascii=True).replace('<','\\u003c');html=(root/'Atlas.html').read_text().replace('<script>','<script>window.ATLAS_LOCAL_DATA='+payload+';window.ATLAS_SESSION='+json.dumps(token)+';</script><script>',1)
  self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'self' https://api.github.com https://api.chess.com; font-src data:; base-uri 'none'; frame-ancestors 'none'");self.end_headers();self.wfile.write(html.encode())
 def do_PUT(self):
  if self.path!='/wallpaper' or not self.authorise(): self.send_error(403);return
  try:
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<=3000000: raise ValueError('Invalid wallpaper size')
   raw=self.rfile.read(n)
   if not valid_wallpaper(raw,self.headers.get('Content-Type','')): raise ValueError('Invalid wallpaper type')
   tmp=home/('wallpaper.'+secrets.token_hex(8)+'.tmp')
   try:
    tmp.write_bytes(raw)
    os.chmod(tmp,0o600)
    os.replace(tmp,wallpaper)
   finally: tmp.unlink(missing_ok=True)
  except (ValueError,OSError): self.send_error(400);return
  self.send_response(204);self.end_headers()
 def do_DELETE(self):
  if self.path.startswith('/attachment/'):
   if not self.authorise(): self.send_error(403);return
   found=self.attachment_file(self.path.split('/')[-1])
   if not found: self.send_error(404);return
   found.unlink();self.send_response(204);self.end_headers();return
  if self.path=='/mail/config' and self.authorise():
   config_path(home).unlink(missing_ok=True);self.send_response(204);self.end_headers();return
  if self.path!='/wallpaper' or not self.authorise(): self.send_error(403);return
  wallpaper.unlink(missing_ok=True)
  self.send_response(204);self.end_headers()
 def do_POST(self):
  if self.path=='/backup/create':
   if not self.authorise(): self.send_error(403);return
   try: return self.json_response(create_complete_backup())
   except (OSError,zipfile.BadZipFile,sqlite3.Error):
    self.send_error(500,'Backup could not be created');return
  if self.path=='/attachment':
   if not self.authorise(): self.send_error(403);return
   try:
    n=int(self.headers.get('Content-Length','0'))
    if not 0<n<=15_000_000: raise ValueError('File must be under 15 MB.')
    raw_name=unquote(self.headers.get('X-Atlas-Filename',''))
    raw_name=raw_name.replace('\\','/').split('/')[-1]
    clean=re.sub(r'[^a-zA-Z0-9._ -]','_',raw_name).strip(' .')[:130]
    if not clean or clean.startswith('.'): raise ValueError('Invalid filename.')
    identifier=secrets.token_hex(16)
    dest=attachments_dir/(identifier+'-'+clean)
    with dest.open('xb') as stream:
     os.fchmod(stream.fileno(),0o600)
     stream.write(self.rfile.read(n))
    return self.json_response({'id':identifier,'name':clean,'size':n,'createdAt':datetime.datetime.now(datetime.timezone.utc).isoformat()})
   except (ValueError,OSError,UnicodeError) as exc:
    self.send_response(400);self.end_headers();return
  if self.path.startswith('/mail/'):
   if not self.authorise(): self.send_error(403);return
   try:
    req=self.json_body()
    if self.path=='/mail/config':
     out=configure(home,req.get('port',2587),req.get('token',''))
    elif self.path=='/mail/read':
     tool=str(req.get('tool',''))
     out=read(home,tool,req.get('args',{}))
    else: self.send_error(404);return
    return self.json_response(out)
   except (ValueError,TypeError,KeyError,MailBridgeError) as exc:
    self.send_response(400);self.send_header('Content-Type','application/json')
    self.send_header('Cache-Control','no-store');self.end_headers()
    self.wfile.write(json.dumps({'error':str(exc)[:240]}).encode());return
  if self.path!='/save' or not self.authorise(): self.send_error(403);return
  try:
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<50_000_000: raise ValueError('Invalid length')
   store(json.loads(self.rfile.read(n)))
  except Exception: self.send_error(400);return
  self.send_response(204);self.end_headers()
server=HTTPServer(('127.0.0.1',args.port),Handler);url=f'http://127.0.0.1:{server.server_port}/?access={token}';print('Atlas running at',url,flush=True)
if not args.no_browser: webbrowser.open(url)
server.serve_forever()