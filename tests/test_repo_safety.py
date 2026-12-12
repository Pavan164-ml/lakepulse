import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_real_data_or_secrets_in_repo():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_no_real_data.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
