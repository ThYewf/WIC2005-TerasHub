"""Student-facing CLI; all routine changes travel through the local API."""
import argparse
import json
import os
import subprocess
import sys
import time
import requests
from .system import ROOT, RUN, runtime
from .intent import load

BASE='http://127.0.0.1:8040'

def request(method,path,body=None,timeout=120):
    token=(RUN/'api.token').read_text().strip()
    r=requests.request(method,BASE+path,json=body,headers={'Authorization':'Bearer '+token},timeout=timeout)
    if not r.ok:raise RuntimeError(f'API {r.status_code}: {r.text}')
    return r.json()

def start_api():
    from .api import init_token
    init_token()
    try:
        request('GET','/health',timeout=2)
        return {'status':'already running'}
    except requests.ConnectionError:pass
    with (RUN/'api.log').open('a') as log:
        p=subprocess.Popen([sys.executable,'-m','uvicorn','terashub.api:app','--host','127.0.0.1','--port','8040','--no-access-log'],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    (RUN/'api.pid').write_text(str(p.pid))
    for _ in range(40):
        if p.poll() is not None:raise RuntimeError('API failed to start; see runtime/api.log')
        try:request('GET','/health',timeout=1);return {'status':'started','pid':p.pid}
        except requests.ConnectionError:time.sleep(.1)
    raise RuntimeError('API startup timed out')

def main():
    p=argparse.ArgumentParser(prog='teras-hub')
    p.add_argument('command',choices=['api-start','api-stop','up','rebuild','down','validate','plan','apply','status','routes','policy','telemetry','audit','monitor','restore-primary','recover'])
    p.add_argument('--intent',type=__import__('pathlib').Path)
    a=p.parse_args();c=load(a.intent)
    if a.command=='api-stop':
        import signal
        pid=int((RUN/'api.pid').read_text())
        argv=__import__('pathlib').Path(f'/proc/{pid}/cmdline').read_bytes()
        if b'uvicorn' not in argv or b'terashub.api:app' not in argv:raise RuntimeError('PID does not belong to Teras Hub API')
        os.kill(pid,signal.SIGTERM)
        result={'status':'stopping'}
    elif a.command=='validate':result={'valid':True}
    elif a.command=='api-start':result=start_api()
    elif a.command in ('up','rebuild'):
        start_api();result=request('POST','/apply',{'intent':c,'rebuild':a.command=='rebuild'})
    elif a.command in ('plan','apply'):result=request('POST','/'+a.command,{'intent':c})
    elif a.command=='down':result=request('POST','/down')
    elif a.command in ('restore-primary', 'recover'):
        result=request('POST','/remediate',{'action':a.command})
    elif a.command=='monitor':
        try:
            while True:
                start=time.monotonic()
                print(json.dumps(request('POST','/remediate',{'action':'tick'})),flush=True)
                time.sleep(max(0,c['monitoring']['interval']-(time.monotonic()-start)))
        except KeyboardInterrupt:return
    else:result=request('GET','/state' if a.command=='status' else '/'+a.command)
    print(json.dumps(result,indent=2))
    if isinstance(result, dict) and result.get('success') is False:
        raise SystemExit(1)

if __name__=='__main__':main()
