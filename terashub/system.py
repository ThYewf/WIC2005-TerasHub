"""Bounded, argument-vector-only lab operations. Never executes shell input."""
import json
import subprocess
import os
from pathlib import Path

# Repository root: this file is terashub/system.py, so go up two levels.
ROOT = Path(__file__).resolve().parents[1]
# Local runtime data such as the API token, saved state and logs. Git ignores it.
RUN = ROOT / 'runtime'

def runtime():
    """Create the runtime folder if needed and return its path.

    Mode 0700 lets only the owner open it, because it holds the API token.
    """
    RUN.mkdir(mode=0o700, exist_ok=True)
    # mkdir does not change a folder that already exists, so set the mode again.
    os.chmod(RUN, 0o700)
    return RUN

def cmd(*args, ns=None, check=True, data=None, timeout=12):
    """Run one command and return its result (returncode, stdout, stderr).

    args:    the program and its arguments, one item each
    ns:      project namespace to run in, without the 'th-' prefix;
             None runs in the lab container's own root namespace
    check:   raise RuntimeError if the command fails; use False when failure is
             an expected result, such as a ping that should be blocked
    data:    text sent to standard input, e.g. a ruleset for 'nft -f -'
    timeout: seconds before the command is stopped with TimeoutExpired, which is
             raised even when check is False
    """
    # Arguments are passed as a list and no shell is used, so characters such as
    # ';' or '|' in a value are plain text and cannot start another command.
    # 'ip netns exec' runs the program inside the chosen network namespace.
    argv = ([ 'ip', 'netns', 'exec', 'th-' + ns] if ns else []) + [str(x) for x in args]
    p = subprocess.run(argv, input=data, text=True, capture_output=True, timeout=timeout)
    # Include the command and its output so that a failure can be diagnosed.
    if check and p.returncode:
        raise RuntimeError(f'{argv}: {p.stderr.strip()} {p.stdout.strip()}')
    return p

def ip(ns, *args, **kw):
    """Run an 'ip' command in a namespace, e.g. ip('edge1', 'route').

    Shortcut for cmd(); keyword options such as check are passed through.
    """
    return cmd('ip', *args, ns=ns, **kw)

def js(*args, ns=None):
    """Run a command that prints JSON and return the parsed data.

    Used to read real kernel state, e.g. js('ip', '-j', 'route', ns='edge1').
    Two iproute2 output problems are corrected here before parsing; both are
    covered by tests/test_discovery.py.
    """
    raw = cmd(*args, ns=ns).stdout
    if args == ('ip', '-j', 'netns', 'list') and not raw.strip():
        # iproute2 prints nothing if /run/netns has never been created.
        return []
    # Only the detailed link listing is affected, so other output is untouched.
    # Ubuntu iproute2 VXLAN fan-map extension emits this token outside JSON.
    if args[:4] == ('ip', '-j', '-d', 'link'):
        raw = raw.replace('fan-map ', '')
    return json.loads(raw)

def save(path, value):
    """Write a value to a JSON file without ever leaving a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write to a temporary file in the same folder, then rename it over the target.
    # The rename is atomic: a reader, or a restart after the controller process is
    # interrupted, sees either the complete old file or the complete new one.
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2) + '\n')
    temp.replace(path)
