"""LangChain brings a client of a hosted tracing service. Prompts stay on this server."""

from __future__ import annotations

import os

from langsmith.utils import get_env_var


def keep_in_house() -> None:
    """Turn that client off, whatever the environment says. Our own traces go on as before."""
    for name in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2"):
        os.environ[name] = "false"
    get_env_var.cache_clear()  # type: ignore[attr-defined]  # it is an lru_cache
