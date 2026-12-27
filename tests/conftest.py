import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from controlwatch.config import AS_OF  # noqa: E402
from controlwatch.simulate import simulate  # noqa: E402


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect(":memory:")
    simulate(c, verbose=False)
    yield c
    c.close()


@pytest.fixture(scope="module")
def as_of():
    return AS_OF
