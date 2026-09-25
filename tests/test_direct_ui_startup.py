"""WHY: the documented PYTHONPATH=src direct-script launch must remain usable."""
import os
from pathlib import Path
import subprocess
import sys


def test_direct_script_imports_without_repository_on_pythonpath(tmp_path):
    root = Path(__file__).resolve().parents[1]
    code = """
import pathlib, runpy, sys
root = pathlib.Path.cwd()
sys.path = [str(root / 'frontend')] + [p for p in sys.path if p and pathlib.Path(p).resolve() != root]
module = runpy.run_path(str(root / 'frontend' / 'demo_app.py'), run_name='startup_probe')
assert module['app'].server.test_client().get('/_dash-layout').status_code == 200
print('DIRECT_STARTUP_OK')
"""
    env = {**os.environ, 'PYTHONPATH': 'src', 'PYTHONIOENCODING': 'utf-8',
           'HEALTH_INDEX_MODELS_DIR': str(tmp_path / 'models'),
           'HEALTH_INDEX_DATA_DIR': str(tmp_path / 'workspace')}
    result = subprocess.run([sys.executable, '-c', code], cwd=root, env=env,
                            capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert result.returncode == 0, result.stderr
    assert 'DIRECT_STARTUP_OK' in result.stdout
