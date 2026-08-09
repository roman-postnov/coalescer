from __future__ import annotations

import pytest

from tests.helpers import FakeDB


@pytest.fixture
def db() -> FakeDB:
    return FakeDB()
