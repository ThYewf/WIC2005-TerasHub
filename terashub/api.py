"""Local authenticated API. All network writers are serialized by the controller."""
import secrets
from typing import Literal
from fastapi import FastAPI, Header, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from .system import RUN, runtime, ip, cmd
from .intent import load, validate, IntentError
from . import controller as ctl, network as net, policy, monitor

TOKEN=RUN/'api.token'

def init_token():
    runtime()
    if not TOKEN.exists():
        import os
        fd=os.open(TOKEN,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:f.write(secrets.token_hex(32))
    return TOKEN.read_text().strip()

def auth(authorization: str=Header(default='')):
    expected=init_token()
    if not secrets.compare_digest(authorization,'Bearer '+expected):raise HTTPException(401,'Authentication required')

app=FastAPI(title='Teras Hub management',dependencies=[Depends(auth)])

@app.middleware('http')
async def bounded_body(request:Request,call_next):
    # Bound streaming bodies too, rather than trusting Content-Length.
    total=bytearray()
    async for chunk in request.stream():
        total.extend(chunk)
        if len(total)>262144:return JSONResponse({'detail':'Request too large'},status_code=413)
    request._body=bytes(total)
    return await call_next(request)

@app.exception_handler(IntentError)
async def invalid(request,exc):return JSONResponse({'detail':str(exc)},status_code=422)

@app.exception_handler(ValueError)
async def conflict(request,exc):return JSONResponse({'detail':str(exc)},status_code=409)

@app.exception_handler(RuntimeError)
async def failed(request,exc):return JSONResponse({'detail':str(exc)},status_code=500)

class Change(BaseModel):
    model_config=ConfigDict(extra='forbid')
    intent:dict
    rebuild:bool=False

class Remediation(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:Literal['tick','restore-primary','recover']='tick'

class Fault(BaseModel):
    model_config=ConfigDict(extra='forbid')
    router:Literal['edge1','edge2','core1','core2']
    link:Literal['l1','l2','l3','l4']
    up:bool

def current():
    operation = ctl.pending()
    if operation:
        return operation['previous']['intent']
    return ctl.read(ctl.STATE, {}).get('intent') or load()

@app.get('/health')
def health():return {'service':'teras-hub','status':'ok','network_present':net.exists('edge1')}

@app.get('/state')
def state():
    c=current()
    return {'kernel':net.discover(c),'policy':policy.snapshot(),'plan':ctl.plan(c)}

@app.get('/routes')
def routes():return {n:{k:v for k,v in s.items() if k.startswith('routes')} for n,s in net.discover(current()).items()}

@app.get('/policy')
def policies():return policy.snapshot()

@app.get('/telemetry')
def telemetry():return monitor.telemetry(current())

@app.get('/audit')
def audit():
    p=RUN/'audit.jsonl'
    import json
    return [json.loads(x) for x in p.read_text().splitlines()[-200:]] if p.exists() else []

@app.post('/plan')
def plan(change:Change):return ctl.plan(change.intent)

@app.post('/apply')
def apply(change:Change):return ctl.reconcile(change.intent,rebuild=change.rebuild)

@app.post('/remediate')
def remediate(r:Remediation):
    if r.action == 'recover':
        return ctl.recover()
    if r.action == 'restore-primary':
        return monitor.restore(current())
    return monitor.tick(current())

@app.post('/fault')
def fault(f:Fault):
    with ctl.locked():
        c = current()
        validate(c)
        if not any(l['name'] == f.link and f.router in (l['a'], l['b']) for l in c['underlay']['links']):
            raise ValueError('Link is not attached to requested project router')
        cmd('sysctl','-qw','net.ipv6.conf.'+f.link+'.keep_addr_on_down=1',ns=f.router)
        ip(f.router,'link','set',f.link,'up' if f.up else 'down')
        if f.up:
            operation = ctl.pending()
            if operation:
                # Restore link-local prerequisites for the pinned probes without
                # choosing either edge's VTEP path on behalf of recovery.
                net.repair_transit(c, f.router, f.link)
            else:
                ctl.change(c)
        ctl.audit({'operation':'fault','router':f.router,'link':f.link,'up':f.up})
    return {'success':True}

@app.post('/down')
def down():return ctl.down(current())
