import asyncio
import os
import sys

import pytest
from mcp import Client, StdioServerParameters, stdio_client

from mcp_postgres.server import create_server


def call(target, name, arguments):
    async def run():
        async with Client(target) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(run())


def test_lists_read_only_tools(database):
    async def run():
        async with Client(create_server(database)) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(run())
    assert {tool.name for tool in tools} == {"list_tables", "describe_table", "query"}
    assert all(tool.annotations.read_only_hint for tool in tools)


def test_query_and_error(database):
    server = create_server(database)
    result = call(server, "query", {"sql": "select 1 as one"})
    assert result.structured_content == {"columns": ["one"], "rows": [[1]], "truncated": False}
    failed = call(server, "query", {"sql": "delete from mcp_test.orders"})
    assert failed.is_error


def test_runs_as_a_separate_process(url):
    env = {**os.environ, "DATABASE_URL": url}
    process = StdioServerParameters(command=sys.executable, args=["-m", "mcp_postgres.server"],
                                    env=env)
    result = call(stdio_client(process), "query", {"sql": "select 2 as two"})
    assert result.structured_content["rows"] == [[2]]


def test_needs_a_database_url(monkeypatch):
    from mcp_postgres.server import main

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL"):
        main()
