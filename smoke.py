"""Requires a local gateway connected to a synthetic core."""

import asyncio
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main():
    base = "http://127.0.0.1:8877"
    headers = {"Authorization": "Bearer " + os.environ["GATEWAY_KEYS"].split(",")[0]}
    async with (
        httpx.AsyncClient(headers=headers, trust_env=False) as http,
        streamable_http_client(base + "/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        assert "verify_url" in [t.name for t in (await client.list_tools()).tools]
        for path, expected in [
            ("agency.example/pay", "matched"),
            ("bank.example/deny", "blocked"),
            ("other.example", "unknown"),
            ("bank.example/?next=x", "review"),
        ]:
            args = {"url": "https://" + path}
            rest = (
                (await http.post(base + "/v1/verify", json=args))
                .raise_for_status()
                .json()
            )
            tool = await client.call_tool("verify_url", args)
            assert not tool.isError
            other = tool.structuredContent
            rest.pop("scan_id", None)
            other.pop("scan_id", None)
            assert (
                rest == other
                and rest["decision"] == expected
                and rest["destination_checked"] is False
            )
            print(expected, "OK")


if __name__ == "__main__":
    asyncio.run(main())
