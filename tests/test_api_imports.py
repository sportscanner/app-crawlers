import subprocess
import sys


def test_the_api_does_not_load_pandas():
    """It takes about 40MB of a 512MB server and no route uses it."""
    code = "import sys, sportscanner.api.root; print('pandas' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip().splitlines()[-1] == "False"
