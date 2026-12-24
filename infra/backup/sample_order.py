"""Places one paper order for the restore test, through the real API code."""

import os
import sys

from fastapi.testclient import TestClient
from harness_api.app import create_app
from harness_api.settings import Settings


def main(number: int) -> None:
    with TestClient(create_app(Settings())) as client:
        headers = {"Authorization": f"Bearer {os.environ['HARNESS_API_TOKEN']}"}
        instruments = client.get("/api/v1/market/instruments", headers=headers).json()
        symbol = instruments["instruments"][number]["symbol"]
        order = {
            "symbol": symbol,
            "side": "BUY",
            "quantity": 1,
            "client_order_id": f"restore-test-{number}",
        }
        client.post("/api/v1/paper/orders", headers=headers, json=order).raise_for_status()


# The API starts helper processes, which import this file again.
if __name__ == "__main__":
    main(int(sys.argv[1]))
