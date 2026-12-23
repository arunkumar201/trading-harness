"""Options of the crash test, and the database and Redis that the API tests start in Docker."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_API_TESTS = Path(__file__).parents[2] / "apps" / "api" / "tests"
sys.path[:0] = [str(Path(__file__).parent), str(_API_TESTS)]

_spec = importlib.util.spec_from_file_location("api_conftest", _API_TESTS / "conftest.py")
assert _spec is not None and _spec.loader is not None
_api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_api)
postgres_server, _redis, redis_server = _api.postgres_server, _api._redis, _api.redis_server


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--kills", type=int, default=10, help="how often to kill core in one day")
    parser.addoption("--seed", type=int, default=54, help="for the moments of the kills")
