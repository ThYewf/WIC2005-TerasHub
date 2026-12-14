"""Tool-output edge cases observed on the reference image."""
from types import SimpleNamespace
from terashub import system

def test_fresh_container_without_netns_directory(monkeypatch):
    monkeypatch.setattr(system,'cmd',lambda *a,**kw:SimpleNamespace(stdout=''))
    assert system.js('ip','-j','netns','list')==[]

def test_ubuntu_vxlan_fan_map_json_extension(monkeypatch):
    raw='[{"linkinfo":{"info_data":{"remote":"10.40.0.12"fan-map ,"id":40100}}}]'
    monkeypatch.setattr(system,'cmd',lambda *a,**kw:SimpleNamespace(stdout=raw))
    assert system.js('ip','-j','-d','link')[0]['linkinfo']['info_data']['id']==40100
