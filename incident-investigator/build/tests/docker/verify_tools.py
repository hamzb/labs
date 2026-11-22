import asyncio
import os
import re
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, "/opt/investigator/scripts")
from agent import ROOT, load_config


EXPECTED = {
    "prometheus": {"query", "range_query", "label_names", "label_values", "metric_metadata", "series",
                   "docs_list", "docs_read", "docs_search", "list_alerts", "list_rules", "list_targets"},
    "kubernetes": {"pods_list_in_namespace", "pods_get", "pods_log", "events_list", "resources_get", "resources_list"},
    "opensearch": {"ListIndexTool", "IndexMappingTool", "SearchIndexTool"},
}
PROBES = {
    "prometheus": ("query", {"query": "up"}),
    "kubernetes": ("pods_list_in_namespace", {"namespace": "application"}),
    "opensearch": ("SearchIndexTool", {"index": "lab-logs-*", "query_dsl": {"query": {"match_all": {}}}, "size": 1000}),
}
FORBIDDEN = {"prometheus": "reload", "kubernetes": "pods_exec", "opensearch": "GenericOpenSearchApiTool"}


def resolve(value):
    return re.sub(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", lambda match: os.environ.get(match.group(1), ""), value)


async def verify():
    config = load_config(ROOT, os.environ.get("INVESTIGATOR_MODEL_PROFILE"))
    for name, settings in config["mcp"]["servers"].items():
        command = [resolve(value) for value in settings["command"]]
        environment = {key: resolve(value) for key, value in settings.get("environment", {}).items()}
        parameters = StdioServerParameters(command=command[0], args=command[1:],
                                           env=dict(os.environ, **environment))
        with open(os.devnull, "w") as errors:
            async with stdio_client(parameters, errlog=errors) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    if {tool.name for tool in tools.tools} != EXPECTED[name]:
                        raise RuntimeError(f"Unexpected tool permissions: {name}")
                    tool, arguments = PROBES[name]
                    result = await session.call_tool(tool, arguments)
                    if result.is_error:
                        raise RuntimeError(f"Downstream read failed: {name}")
                    secret = os.environ["OPENSEARCH_LOG_READER_PASSWORD"]
                    if any(secret in str(result) for secret in (secret, "smoke-kube-canary")):
                        raise RuntimeError("Credential found in tool output")
                    rejected = False
                    try:
                        result = await session.call_tool(FORBIDDEN[name], {})
                        rejected = result.is_error
                    except Exception:
                        rejected = True
                    if not rejected:
                        raise RuntimeError(f"Forbidden tool accepted: {name}")
                    if name == "opensearch":
                        if any("opensearch_password" in tool.input_schema.get("properties", {}) for tool in tools.tools):
                            raise RuntimeError("Credentials exposed in tool schema")
                        result = await session.call_tool("SearchIndexTool", dict(arguments, opensearch_url="http://127.0.0.1:1"))
                        if not result.is_error:
                            raise RuntimeError("Connection override was accepted")
        print(f"{name}: read access and tool restrictions verified")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(verify(), timeout=120))
