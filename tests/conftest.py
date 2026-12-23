"""The database and Redis that the API tests start in Docker, for the tests of whole processes."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_API_TESTS = Path(__file__).parents[1] / "apps" / "api" / "tests"
sys.path.insert(0, str(_API_TESTS))

_spec = importlib.util.spec_from_file_location("api_conftest", _API_TESTS / "conftest.py")
assert _spec is not None and _spec.loader is not None
_api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_api)
postgres_server, _redis, redis_server = _api.postgres_server, _api._redis, _api.redis_server
engine = _api.engine
