"""Bounded, argument-vector-only lab operations. Never executes shell input."""
import json
import subprocess
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runtime'

def runtime():
    RUN.mkdir(mode=0o700, exist_ok=True)
    os.chmod(RUN, 0o700)
    return RUN

def cmd(*args, ns=None, check=True, data=None, timeout=12):
    argv = ([ 'ip', 'netns', 'exec', 'th-' + ns] if ns else []) + [str(x) for x in args]
    p = subprocess.run(argv, input=data, text=True, capture_output=True, timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(f'{argv}: {p.stderr.strip()} {p.stdout.strip()}')
    return p

def ip(ns, *args, **kw):
    return cmd('ip', *args, ns=ns, **kw)

def js(*args, ns=None):
    raw = cmd(*args, ns=ns).stdout
    if args == ('ip', '-j', 'netns', 'list') and not raw.strip():
        # iproute2 prints nothing if /run/netns has never been created.
        return []
    # Ubuntu iproute2 VXLAN fan-map extension emits this token outside JSON.
    if args[:4] == ('ip', '-j', '-d', 'link'):
        raw = raw.replace('fan-map ', '')
    return json.loads(raw)

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2) + '\n')
    temp.replace(path)
