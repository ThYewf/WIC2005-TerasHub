"""Verify the lab through the supported authenticated pipeline."""
from terashub.__main__ import start_api, request
from terashub.intent import load
start_api()
r=request('POST','/apply',{'intent':load()})
print(r)
assert r['success'] and all(r['verification'].values())
