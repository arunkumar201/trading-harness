from __future__ import annotations

from api_support import Client


async def test_requests_are_counted_by_route_and_status(client: Client) -> None:
    await client.get("/api/v1/market/bars/ZELQORA")
    await client.get("/api/v1/market/bars/NOPE")
    text = (await client.get("/metrics")).text
    route = 'method="GET",route="/api/v1/market/bars/{symbol}"'
    assert f'http_requests_total{{{route},status="200"}} 1.0' in text
    assert f'http_requests_total{{{route},status="404"}} 1.0' in text
    assert f"http_request_duration_seconds_count{{{route}}} 2.0" in text


async def test_made_up_paths_and_methods_share_one_label(client: Client) -> None:
    await client.get("/secret-path-1")
    await client.request("MADEUP", "/secret-path-2")
    text = (await client.get("/metrics")).text
    assert "secret-path" not in text
    assert "MADEUP" not in text
    assert 'route="unmatched"' in text


async def test_unknown_worldmonitor_categories_are_exported(client: Client) -> None:
    client.services.worldmonitor.unknown_categories.inc()
    text = (await client.get("/metrics")).text
    assert "worldmonitor_unknown_categories_total 1.0" in text
