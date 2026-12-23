import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has drive letters")
def test_storefront_tests_pass_from_a_lowercase_drive_letter() -> None:
    # Terminals may start in c:\ instead of C:\. Vitest then loads itself twice and finds no tests.
    folder = str(ROOT)
    env = {name: value for name, value in os.environ.items() if "MAKE" not in name.upper()}

    result = subprocess.run(
        ["make", "--eval", "probe: ; $(NPM) test", "probe"],
        cwd=folder[0].lower() + folder[1:],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
