"""Recreate the actual API writer kill in the dedicated lab."""
import importlib.util
from pathlib import Path

import pytest
import requests

from terashub.__main__ import BASE


@pytest.mark.live
def test_live_curveball_interrupted_api(live_config):
    script = Path(__file__).resolve().parents[1] / 'scripts/curveball.py'
    spec = importlib.util.spec_from_file_location('curveball_demo', script)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    assert requests.post(BASE + '/remediate', json={'action': 'recover'}, timeout=3).status_code == 401
    result = demo.run()
    assert result['writer_exit_code'] == -9
    assert result['automatic_check']['unfinished']
    assert result['recovery']['action'] == 'complete_target'
    assert result['cleanup']['accepted_path'] == 'primary'
