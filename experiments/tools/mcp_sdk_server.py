#!/usr/bin/env python3
"""외부 MCP 서버 호환성 검증용 참조 서버.

공식 MCP Python SDK 2.x `MCPServer`로 Streamable HTTP 서버를 띄운다. target tool-runtime의
`mcp-clients` 설정이 원격 툴을 발견·실행하는지 확인하는 데 사용한다.

    uv run --project experiments --with 'mcp>=2.3' \
      python experiments/tools/mcp_sdk_server.py --port 9000
"""

from __future__ import annotations

import argparse

from mcp.server.mcpserver import MCPServer

server = MCPServer("aiops-reference-mcp", version="1.0.0")


@server.tool()
def word_count(text: str) -> dict[str, int]:
    """Count whitespace-separated words."""
    return {"words": len(text.split())}


@server.tool()
def sum_numbers(values: list[float]) -> dict[str, float]:
    """Sum a list of numbers."""
    return {"sum": float(sum(values))}


@server.tool()
def describe_person(name: str, age: int) -> dict[str, str]:
    """Describe a person."""
    return {"description": f"{name} is {age}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000)
    args = parser.parse_args()
    server.run("streamable-http", host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
