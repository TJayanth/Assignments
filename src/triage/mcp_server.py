"""The four record lookups as MCP tools, on stdio only. See docs/TOOLS.md."""
import json

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from triage.tools import failure
from triage.validation import RECORD_LOOKUPS, Validator, schemas, shown

LISTED = [Tool(name=f["name"], description=f["description"], input_schema=f["parameters"])
          for f in (s["function"] for s in schemas()) if f["name"] in RECORD_LOOKUPS]


class AnyID(Validator):
    """A client has no case, so an ID is checked for its format only."""

    def seen(self, value):
        return True


def call(records, name, arguments):
    if name not in RECORD_LOOKUPS:
        return failure("unknown_tool",
                       f"no tool {shown(name)}; tools are {', '.join(RECORD_LOOKUPS)}")
    return AnyID().call(records, name, arguments)


def build(records):
    async def list_tools(ctx, params):
        return ListToolsResult(tools=LISTED)

    async def call_tool(ctx, params):
        # The SDK does not apply the input schema, so every check happens in call.
        result = call(records, params.name, params.arguments or {})
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(result))],
                              is_error=not result["ok"])

    return Server("outage-records", on_list_tools=list_tools, on_call_tool=call_tool)


async def serve(records):
    server = build(records)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())
