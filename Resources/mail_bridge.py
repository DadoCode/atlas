"""Optional read-only local Mailspring MCP bridge. No cloud proxy or OAuth tokens in Atlas workspace.
User enables Mailspring's own local MCP server and supplies its localhost port/token.
Mailspring handles Gmail / Outlook authentication. Atlas cannot access mail otherwise.
"""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

READ_TOOLS = frozenset(('list_accounts','list_folders','list_threads','search_mail','get_thread','get_message'))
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
        with urlopen(req,timeout=8) as res:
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
    if name not in READ_TOOLS: raise MailBridgeError('This mail action is not allowed.')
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
    elif name in ('list_accounts','list_folders','list_threads'):
        params={}
    elif name in ('get_thread','get_message'):
        # Caller must explicitly select an ID. Never accept arbitrary tool arguments.
        identifier=str(params.get('id','')).strip()[:200]
        if not identifier: raise MailBridgeError('Choose an email first.')
        props=(offered[name].get('inputSchema') or {}).get('properties',{})
        field=next((x for x in ('id','threadId','thread_id','messageId','message_id') if x in props),'id')
        params={field:identifier}
    result,_=_request(port,token,'tools/call',{'name':name,'arguments':params},sid=sid)
    if result.get('isError'): raise MailBridgeError('Mailspring could not read this mail item.')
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
