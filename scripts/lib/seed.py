"""Loads sample data through the public API. Standard library only, for any Python 3.9+."""

# ruff: noqa: S310 - the address is always the local API

import json
import os
import sys
import urllib.error
import urllib.request

API = os.environ["API_URL"] + "/api/v1"
TOKEN = os.environ.get("HARNESS_API_TOKEN", "")
PASSWORD = os.environ.get("HARNESS_PASSWORD", "")
login = {}


def call(method, path, body=None):
    headers = {"Content-Type": "application/json"}
    if login:
        headers.update(login)
    elif TOKEN and not PASSWORD:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            if path == "/session":
                login["Cookie"] = response.headers["Set-Cookie"].split(";")[0]
                return None
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"Error: {method} {path} answered {error.code}: {error.read().decode()[:300]}")
    except OSError as error:
        sys.exit(f"Error: the API at {API} is not answering ({error}). Start it first.")


def main():
    # A backtest shows only to whoever ran it, so run it as the person who opens the app.
    if PASSWORD:
        call("POST", "/session", {"password": PASSWORD})
        login["Origin"] = os.environ["API_URL"]

    overview = call("GET", "/market/overview")
    if not overview["meta"]["synthetic"]:
        sys.exit("Error: this app uses real prices, so no sample orders were placed.")

    if call("GET", "/research/backtests")["runs"]:
        print("==> A backtest is already there")
    else:
        call("POST", "/research/backtests", {})
        print("==> Ran one backtest")

    symbols = [item["symbol"] for item in call("GET", "/market/instruments")["instruments"][:3]]
    for symbol in symbols:
        # The API returns the first order again when it sees the same client_order_id.
        order = {
            "symbol": symbol,
            "side": "BUY",
            "quantity": 1,
            "client_order_id": f"sample-{symbol}",
        }
        print(f"==> Paper order: 1 {symbol}, {call('POST', '/paper/orders', order)['status']}")
    print("==> Sample data is in")


main()
