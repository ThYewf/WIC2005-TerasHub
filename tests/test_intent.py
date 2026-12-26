"""Real pyang/yanglint validation, independent semantic rejection cases."""
import copy
import pytest
import yaml
from terashub.intent import load,validate,IntentError,UniqueLoader
from terashub import controller

@pytest.fixture
def config():return load()

def change(c,path,value):
    parts=path.split('.')
    for k in parts[:-1]:c=c[int(k)] if isinstance(c,list) else c[k]
    k=parts[-1];c[int(k) if isinstance(c,list) else k]=value

BAD=[
 ('unknown',True),('underlay.mtu',1200),('underlay.active_path','else'),
 ('overlay.mtu',1490),('overlay.port',0),('monitoring.interval',0),('monitoring.failures',0),('monitoring.cooldown',1),('monitoring.max_attempts',2),
 ('policy.backend','normal'),('policy.permit_tcp',[80,8080,5201]),('policy.permit_tcp',[80]),('policy.permit_tcp',[80,5201,65536]),('policy.allow_icmp',False),
 ('tenants.0.vni',0),('tenants.0.vni',16777216),('tenants.1.vni',40100),('tenants.1.name','startup'),
 ('tenants.0.endpoints.1.ipv4','10.40.100.11/24'),('tenants.0.endpoints.1.ipv6','fd00:3540:100::11/64'),
 ('tenants.0.endpoints.1.ipv4','10.40.101.12/24'),('tenants.0.endpoints.1.ipv4','10.40.100.12/25'),
 ('tenants.0.endpoints.1.ipv4','10.40.100.255/24'),('tenants.0.endpoints.1.ipv6','fd00:3540:100::/64'),
 ('tenants.0.endpoints.1.floor',1),('tenants.0.endpoints.1.name','bad'),('tenants.0.endpoints.1.name',';reboot'),
 ('tenants.0.subnet4','192.168.1.0/24'),('tenants.0.subnet6','fd01:3540:100::/64'),('tenants.0.subnet4','10.40.100.1/24'),
 ('underlay.routers.0.ipv4','10.41.0.11/32'),('underlay.routers.0.ipv4','fd00:3540::11/128'),('underlay.routers.0.ipv4','10.40.0.31/32'),
 ('underlay.routers.0.ipv4','10.40.0.12/32'),('underlay.routers.0.ipv4','10.40.0.11/24'),('underlay.routers.0.name','edge3'),
 ('underlay.links.0.a','absent'),('underlay.links.0.b','edge1'),('underlay.links.0.b4','10.40.21.2/30'),
 ('underlay.links.0.a4','10.40.20.0/30'),('underlay.links.0.a4','10.40.20.1/29'),('underlay.links.0.name','bad'),
 ('underlay.links.2.a4','10.40.20.1/30'),('underlay.links.0.a6','fd00:3540:20:1::1/80'),
]
@pytest.mark.parametrize('path,value',BAD)
def test_reject(config,path,value):
    change(config,path,value)
    with pytest.raises(IntentError):validate(config)

def test_valid_overlap(config):
    assert config['tenants'][0]['endpoints'][0]['ipv4']==config['tenants'][1]['endpoints'][0]['ipv4']
    assert validate(config)==config

@pytest.mark.parametrize('path',[('underlay',),('overlay',),('policy',),('monitoring',),('tenants',),('underlay','active_path'),('tenants',0,'vni'),('tenants',0,'endpoints',0,'ipv6')])
def test_required(config,path):
    c=config
    for k in path[:-1]:c=c[k]
    del c[path[-1]]
    with pytest.raises(IntentError):validate(config)

def test_yaml_duplicates():
    with pytest.raises(IntentError):yaml.load('a: 1\na: 2',Loader=UniqueLoader)

def test_unsupported_yaml_tag():
    with pytest.raises(yaml.YAMLError):yaml.load('!!python/object:os.system {}',Loader=UniqueLoader)

def test_invalid_before_any_discovery_or_mutation(config,monkeypatch):
    config['tenants'][0]['vni']=0
    def forbidden(*a,**kw):raise AssertionError('Production state accessed for invalid intent')
    monkeypatch.setattr(controller.net,'discover',forbidden)
    monkeypatch.setattr(controller,'locked',forbidden)
    with pytest.raises(IntentError):controller.reconcile(config)

def test_valid_supported_variations(config):
    config['policy']['backend']='ovs';config['underlay']['active_path']='backup';config['policy']['permit_tcp'].append(443)
    assert validate(config)
