"""MCP 서버를 실제 stdio로 띄워 도구 목록과 호출 하나를 확인하는 점검 스크립트.

실행: uv run python scripts/mcp_smoke.py
"""

import asyncio
import os
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def main():
    # env 를 직접 넘긴다: MCP 클라이언트는 기본으로 PATH·HOME 같은 몇 개만 넘겨서,
    # REBAL_HOME(시험용 폴더)·REBAL_DATABASE_URL 을 줘도 서버가 무시하고 실제 state/rebal.db 를 쓰게 된다.
    params = StdioServerParameters(command=sys.executable, args=["-m", "rebal_mcp.server"], env=dict(os.environ))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            print("tools:", [t.name for t in tools.tools])
            res = await s.call_tool("read_portfolio", {"fund_id": "FUND-B"})
            print("isError:", res.is_error)
            print(res.content[0].text[:400])


asyncio.run(main())
