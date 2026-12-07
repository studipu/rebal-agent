"""MCP 서버를 실제 stdio로 띄워 도구 목록과 호출 하나를 확인하는 점검 스크립트.

실행: uv run python scripts/mcp_smoke.py
"""

import asyncio
import json
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def main():
    params = StdioServerParameters(command=sys.executable, args=["-m", "rebal_mcp.server"])
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            print("tools:", [t.name for t in tools.tools])
            res = await s.call_tool("read_portfolio", {"fund_id": "FUND-B"})
            print("isError:", res.is_error)
            print(res.content[0].text[:400])


asyncio.run(main())
