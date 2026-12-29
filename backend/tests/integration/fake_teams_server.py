"""Mimics the sign-in tools: the pending login lives only in this process."""

import json

from mcp.server.fastmcp import FastMCP

server = FastMCP("fake-teams")
state = {"started": False, "checks": 0}


@server.tool()
def teams_login() -> str:
    state["started"] = True
    return json.dumps({"verificationUrl": "https://example.test/login", "userCode": "AB12"})


@server.tool()
def teams_status() -> str:
    state["checks"] += 1
    return json.dumps({"signedIn": state["started"] and state["checks"] >= 2})


server.run()
