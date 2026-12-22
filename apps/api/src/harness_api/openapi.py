"""Prints the OpenAPI schema: ``python -m harness_api.openapi > openapi.json``."""

from __future__ import annotations

import sys

import orjson

from harness_api.app import create_app
from harness_api.settings import Settings


def main() -> None:
    schema = create_app(Settings()).openapi()
    options = orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE
    sys.stdout.buffer.write(orjson.dumps(schema, option=options))


if __name__ == "__main__":
    main()
