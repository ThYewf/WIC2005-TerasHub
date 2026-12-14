import json
import yaml
from terashub import network, policy
from terashub.system import ROOT, save
c=yaml.safe_load((ROOT/'intent/teras.yaml').read_text())
network.build(c)
policy.install(c['policy'])
results=network.connectivity(c)
save(ROOT/'evidence/baseline/initial-network.json', {'connectivity':results,'primary':network.probe('primary'),'backup':network.probe('backup'),'state':network.discover(c),'policy':policy.snapshot()})
print(json.dumps(results,indent=2))
assert all(results.values())
