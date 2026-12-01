from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping

import pytest


# psycopg async cannot run on Windows' default ProactorEventLoop, so tests use a selector loop
def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
    return {"selector": asyncio.SelectorEventLoop}
