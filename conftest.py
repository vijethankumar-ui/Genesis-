"""Every test runs against a throwaway GENESIS, never your own data."""

import pytest

from security_testing import lab


@pytest.fixture(scope="session", autouse=True)
def world():
    lab.build()
