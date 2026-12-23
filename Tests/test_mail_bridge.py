"""Free local-only Mailspring MCP bridge tests with a fake mailbox (never real mail)."""
import json
import os
import sys
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.parse import urlsplit, urlunsplit
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_workspace_roundtrip import launch,stop,served_data

class StubMCP(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        n=int(self.headers.get('Content-Length','0'))
        data=json.loads(self.rfile.read(n))
        if self.headers.get('Authorization') != 'Bearer '+('t'*40):
            self.send_error(403); return
        method=data['method']
        if method=='notifications/initialized':
            self.send_response(202);self.end_headers();return
        if method=='initialize':
            result={'protocolVersion':'2025-06-18','capabilities':{'tools':{}},'serverInfo':{'name':'test-mail','version':'1'}}
        elif method=='tools/list':
            result={'tools':[{'name':'list_accounts','inputSchema':{'type':'object','properties':{}}},
                             {'name':'search_mail','inputSchema':{'type':'object','properties':{'query':{'type':'string'}}}},
                             {'name':'list_threads','inputSchema':{'type':'object','properties':{}}},
                             {'name':'reply_to_thread','inputSchema':{'type':'object','properties':{'threadId':{'type':'string'},'body':{'type':'string'}}}},
                             {'name':'list_calendars','inputSchema':{'type':'object','properties':{}}},
                             {'name':'list_events','inputSchema':{'type':'object','properties':{'calendarId':{'type':'string'},'start':{'type':'string'},'end':{'type':'string'}}}}]}
        elif method=='tools/call':
            arg=data['params']
            if arg['name']=='list_accounts': result={'content':[{'type':'text','text':'[]'}]}
            elif arg['name']=='list_threads': result={'content':[{'type':'text','text':'{"threads":[]}'}]}
            elif arg['name']=='search_mail':
                if arg['arguments'].get('query') != 'atlas search': self.send_error(400);return
                result={'content':[{'type':'text','text':'{"threads":[{"id":"fake-1","subject":"Example"}]}'}]}
            elif arg['name']=='list_calendars':
                result={'content':[{'type':'text','text':'[{"id":"calendar-1","name":"Personal"}]'}]}
            elif arg['name']=='list_events':
                if arg['arguments']!={'calendarId':'calendar-1','start':'2026-12-01','end':'2027-01-01'}:
                    self.send_error(400);return
                result={'content':[{'type':'text','text':'[{"id":"event-1","title":"Example meeting","start":"2026-12-28"}]'}]}
            elif arg['name']=='reply_to_thread':
                if arg['arguments'] != {'threadId':'fake-1','body':'Thanks for the update.','type':'reply'}:
                    self.send_error(400);return
                result={'content':[{'type':'text','text':'{"draftId":"example-draft"}'}]}
            else: self.send_error(400);return
        else: self.send_error(400);return
        content=json.dumps({'jsonrpc':'2.0','id':data.get('id'),'result':result}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)

class TestMailBridge(unittest.TestCase):
    def test_local_connection_read_and_disconnect(self):
        mcp=HTTPServer(('127.0.0.1',0),StubMCP)
        worker=threading.Thread(target=mcp.serve_forever,daemon=True);worker.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                home=Path(tmp)
                atlas,url=launch(home)
                try:
                    _,token=served_data(url)
                    base=urlunsplit((*urlsplit(url)[:2], '/', '', ''))
                    def req(method,path,body=None,authenticated=True):
                        data=json.dumps(body).encode() if body is not None else None
                        headers={'Content-Type':'application/json'}
                        if authenticated:headers['X-Atlas-Session']=token
                        return urlopen(Request(base+path,data=data,headers=headers,method=method),timeout=10)
                    with self.assertRaises(HTTPError) as forbidden:
                        req('GET','mail/status',authenticated=False)
                    self.assertEqual(forbidden.exception.code,403)
                    with req('GET','mail/status') as r:
                        self.assertFalse(json.load(r)['connected'])
                    with req('POST','mail/config',{'port':mcp.server_port,'token':'t'*40}) as r:
                        self.assertTrue(json.load(r)['connected'])
                    credentials=home/'mail-bridge.json'
                    self.assertEqual(stat.S_IMODE(credentials.stat().st_mode),0o600)
                    self.assertNotIn('t'*40,(home/'atlas.sqlite3').read_bytes().decode('latin1'))
                    with req('POST','mail/read',{'tool':'search_mail','args':{'query':'atlas search'}}) as r:
                        data=json.load(r)
                    self.assertIn('Example',str(data))
                    with req('POST','mail/read',{'tool':'reply_to_thread','args':{'threadId':'fake-1','body':'Thanks for the update.'}}) as r:
                        self.assertIn('example-draft',str(json.load(r)))
                    with req('POST','mail/read',{'tool':'list_calendars','args':{}}) as r:
                        self.assertIn('calendar-1',str(json.load(r)))
                    with req('POST','mail/read',{'tool':'list_events','args':{'calendarId':'calendar-1','start':'2026-12-01','end':'2027-01-01'}}) as r:
                        self.assertIn('Example meeting',str(json.load(r)))
                    with self.assertRaises(HTTPError) as bad_calendar:
                        req('POST','mail/read',{'tool':'list_events','args':{'calendarId':'calendar-1','start':'garbage','end':'2027-01-01'}})
                    self.assertEqual(bad_calendar.exception.code,400)
                    with self.assertRaises(HTTPError) as denied:
                        req('POST','mail/read',{'tool':'send_draft','args':{}})
                    self.assertEqual(denied.exception.code,400)
                    with req('DELETE','mail/config') as r:self.assertEqual(r.status,204)
                    self.assertFalse(credentials.exists())
                finally:stop(atlas)
        finally:
            mcp.shutdown();mcp.server_close();worker.join(timeout=3)

if __name__ == '__main__':unittest.main()
