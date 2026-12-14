from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from dialler.api import create_app
from dialler.worker import IST


@pytest.fixture
def api():
    with TestClient(create_app(isolated=True)) as client:
        yield client


@pytest.fixture
def pool(api):
    return api.app.state.pool


@pytest.fixture
def noon():
    return lambda: datetime(2026, 12, 15, 12, tzinfo=IST)
