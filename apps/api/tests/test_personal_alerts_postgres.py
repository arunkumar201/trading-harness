"""The same on PostgreSQL, signed in as the app does on a server, where row security counts too."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from api_support import Connect
from test_personal_alerts import (
    Office,
    opened,
    test_a_mail_server_that_is_away_loses_nothing,
    test_one_company_never_gets_the_alerts_of_another,
    test_quiet_hours_over_midnight_end_in_one_message,
    test_two_people_each_get_what_they_chose_of_the_same,
)

pytestmark = pytest.mark.integration
__all__ = [
    "test_a_mail_server_that_is_away_loses_nothing",
    "test_one_company_never_gets_the_alerts_of_another",
    "test_quiet_hours_over_midnight_end_in_one_message",
    "test_two_people_each_get_what_they_chose_of_the_same",
]


@pytest.fixture
def database_url(postgres_as_app: str) -> str:
    return postgres_as_app


@pytest.fixture
async def office(connect: Connect, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Office]:
    async with opened(connect, monkeypatch, 3600, auto_migrate=False) as found:
        yield found
