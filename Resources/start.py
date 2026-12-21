from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import json, secrets, webbrowser, os, sqlite3, datetime, argparse, fcntl, sys, shutil
from urllib.parse import urlsplit, parse_qs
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
def valid_wallpaper(content, mime):
 return ((mime=='image/png' and content.startswith(b'\x89PNG\r\n\x1a\n')) or
         (mime=='image/jpeg' and content.startswith(b'\xff\xd8\xff')) or
         (mime=='image/webp' and content[:4]==b'RIFF' and content[8:12]==b'WEBP'))
def wallpaper_mime(content):
 for typ in ('image/png','image/jpeg','image/webp'):
  if valid_wallpaper(content, typ): return typ
 return None
# Read-only Apple Mail integration. macOS requests Automation permission.
# Mail stays the account provider; no passwords, tokens or message bodies are stored.
MAIL_SCRIPT = "on cleanText(valueToClean)\n  try\n    set v to valueToClean as text\n  on error\n    set v to \"\"\n  end try\n  set oldDelimiters to AppleScript's text item delimiters\n  set AppleScript's text item delimiters to {ASCII character 30, ASCII character 31, return, linefeed}\n  set fragments to text items of v\n  set AppleScript's text item delimiters to \" \"\n  set v to fragments as text\n  set AppleScript's text item delimiters to oldDelimiters\n  return v\nend cleanText\n\nset outLines to {}\ntell application \"Mail\"\n  set totalMessages to count of messages of inbox\n  set pageSize to 25\n  if totalMessages < pageSize then set pageSize to totalMessages\n  repeat with n from 1 to pageSize\n    try\n      set m to message n of inbox\n      set s to my cleanText(subject of m)\n      set f to my cleanText(sender of m)\n      set d to my cleanText(date received of m)\n      set readFlag to read status of m as text\n      set end of outLines to (s & (ASCII character 31) & f & (ASCII character 31) & d & (ASCII character 31) & readFlag)\n    end try\n  end repeat\nend tell\nset oldDelimiters to AppleScript's text item delimiters\nset AppleScript's text item delimiters to ASCII character 30\nset resultText to outLines as text\nset AppleScript's text item delimiters to oldDelimiters\nreturn resultText"
def local_mail_preview():
 import subprocess
 try:
  completed = subprocess.run(['/usr/bin/osascript', '-e', MAIL_SCRIPT],
   capture_output=True, text=True, timeout=18, check=False)
 except (OSError, subprocess.TimeoutExpired):
  return {'available':False,'message':'Apple Mail did not respond. Open Mail and try again.'}
 if completed.returncode:
  # Do not echo script errors: system errors can contain account identifiers.
  return {'available':False,'message':'Could not read Apple Mail. Check that an account is configured and allow Automation access if macOS asks.'}
 records=[]
 for line in completed.stdout.strip().split(chr(30)):
  fields=line.split(chr(31))
  if len(fields)!=4: continue
  subject,sender,received,read=fields
  records.append({'subject':subject[:500],'sender':sender[:500],
                  'received':received[:160], 'read':read.strip().lower()=='true'})
 return {'available':True,'messages':records}

class Handler(BaseHTTPRequestHandler):
 def allowed(self): return self.headers.get('Host')==f'127.0.0.1:{server.server_port}'
 def authorise(self): return self.allowed() and secrets.compare_digest(self.headers.get('X-Atlas-Session',''),token)
 def do_GET(self):
  parsed=urlsplit(self.path)
  if parsed.path=='/mail/preview':
   if not self.authorise(): self.send_error(403);return
   payload=json.dumps(local_mail_preview(),ensure_ascii=True).encode('utf-8')
   self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(payload);return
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
  if self.path!='/wallpaper' or not self.authorise(): self.send_error(403);return
  wallpaper.unlink(missing_ok=True)
  self.send_response(204);self.end_headers()
 def do_POST(self):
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