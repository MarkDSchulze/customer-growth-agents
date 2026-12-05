"""MCP server for customer-side agents (ADR-016).

A thin layer over the agent channel (ADR-015): every tool calls the same service function as
the matching `/v2/agent` REST endpoint, so mandate rules, idempotency, audit, the approval
limit and the gateway recheck apply unchanged. No business rule lives only here.
"""

from growth.mcp.server import TOOLS, build_server

__all__ = ["TOOLS", "build_server"]
