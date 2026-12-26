import subprocess
import time
import pytest
from terashub.system import ROOT
from terashub.intent import load
from terashub.__main__ import start_api,request

@pytest.fixture(scope='session')
def live_config():
    start_api();c=load();request('POST','/apply',{'intent':c})
    return c

@pytest.fixture(scope='session')
def services(live_config):
    processes=[]
    folder=ROOT/'evidence/baseline';folder.mkdir(parents=True,exist_ok=True)
    try:
        for ns in ('st2','rs2','iot2'):
            log=(folder/(ns+'-services.log')).open('a')
            p=subprocess.Popen(['ip','netns','exec','th-'+ns,'python','-m','terashub.service',ns],cwd=ROOT,stdout=log,stderr=log,stdin=subprocess.DEVNULL)
            log.close();processes.append(p)
        log=(folder/'iperf-server.log').open('a')
        p=subprocess.Popen(['ip','netns','exec','th-st2','iperf3','-s'],stdout=log,stderr=log,stdin=subprocess.DEVNULL)
        log.close();processes.append(p)
        time.sleep(.4)
        assert all(p.poll() is None for p in processes),'Test service failed to bind; inspect evidence logs'
        yield processes
    finally:
        for p in processes:
            if p.poll() is None:p.terminate()
        for p in processes:
            try:p.wait(timeout=4)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=2)
