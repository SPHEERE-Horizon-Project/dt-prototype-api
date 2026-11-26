"""The DRYCOLD weather file of ASHRAE Standard 140, for the tests marked ``bestest``.

The file belongs to the Standard and is not stored in this repository. Give its path in
``DT_BESTEST_WEATHER``, which is the normal way; without the variable the folder beside
the repository is used (``../ASHRAE_140_BESTEST/Weather data file/DRYCOLDTMY.epw``).
Every test that needs the file carries the marker ``bestest`` and fails when the file is
not found: on a machine without it select ``-m "not bestest"``. The annual simulation of
the whole matrix also carries ``bestest_full`` (see docs/sequential_validation.md).
"""
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WEATHER = ROOT.parent / "ASHRAE_140_BESTEST" / "Weather data file" / "DRYCOLDTMY.epw"


def weather_path() -> Path | None:
    candidate = Path(os.environ.get("DT_BESTEST_WEATHER", DEFAULT_WEATHER))
    return candidate if candidate.is_file() else None


@pytest.fixture(scope="session")
def drycold():
    path = weather_path()
    if path is None:
        pytest.fail("DRYCOLD weather file not available; set DT_BESTEST_WEATHER")
    return path
