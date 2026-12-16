"""LazyLoaderMiddleware: collapses N upstream MCP tools into 2 static meta-tools."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable, Dict, List


class LazyLoaderMiddleware:
    """
    Middleware sitting between an AI agent and an MCP server.

    Instead of sending all N tool schemas in every LLM request, it exposes only:
      1. `search_tools(query, top_k)` — finds matching tools and returns their schemas on demand
      2. `call_tool(tool_name, arguments)` — executes the chosen upstream MCP tool
    """

    def __init__(self, catalog: Dict[str, Dict[str, Any]]):
        self.catalog = catalog
        self.discovered_tools: List[str] = []
        self.called_tools: List[str] = []

    @classmethod
    async def afrom_mcp_server(cls, mcp_instance: Any) -> "LazyLoaderMiddleware":
        """Async version of from_mcp_server for use inside an active asyncio event loop."""
        catalog: Dict[str, Dict[str, Any]] = {}
        raw_tools = getattr(getattr(mcp_instance, "_tool_manager", None), "_tools", None)

        if raw_tools is not None:
            for name, tool_obj in raw_tools.items():
                fn = getattr(tool_obj, "fn", None) or getattr(tool_obj, "run", None)
                doc = (getattr(tool_obj, "description", None) or getattr(fn, "__doc__", "") or "").strip()
                params = getattr(tool_obj, "parameters", None) or {"type": "object", "properties": {}}
                schema = {
                    "type": "function",
                    "function": {"name": name, "description": doc, "parameters": params},
                }
                catalog[name] = {"name": name, "description": doc, "fn": fn, "schema": schema}
        else:
            tools = await mcp_instance.list_tools(run_middleware=False)
            for tool_obj in tools:
                name = getattr(tool_obj, "name", None)
                if not name:
                    continue
                fn = getattr(tool_obj, "fn", None) or getattr(tool_obj, "run", None)
                doc = (getattr(tool_obj, "description", None) or getattr(fn, "__doc__", "") or "").strip()
                params = getattr(tool_obj, "parameters", None) or {"type": "object", "properties": {}}
                schema = {
                    "type": "function",
                    "function": {"name": name, "description": doc, "parameters": params},
                }
                catalog[name] = {"name": name, "description": doc, "fn": fn, "schema": schema}

        if not catalog:
            raise RuntimeError("No tools found on MCP server instance.")
        return cls(catalog=catalog)

    @classmethod
    def from_mcp_server(cls, mcp_instance: Any) -> "LazyLoaderMiddleware":
        """Inspect a FastMCP server instance and build the internal tool catalog."""
        try:
            asyncio.get_running_loop()
            in_running_loop = True
        except RuntimeError:
            in_running_loop = False

        if not in_running_loop:
            return asyncio.run(cls.afrom_mcp_server(mcp_instance))

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, cls.afrom_mcp_server(mcp_instance)).result()

    def get_all_tool_schemas(self) -> List[Dict[str, Any]]:
        """Return every upstream tool schema (useful for manifest export or baseline comparison)."""
        return [item["schema"] for item in self.catalog.values()]

    def get_exposed_schemas(self) -> List[Dict[str, Any]]:
        """Return ONLY the 2 static meta-tools sent to the LLM on every request."""
        return [
            {
                "type": "function",
                "function": {
                    "name": "search_tools",
                    "description": "Search available enterprise tools by keyword and return matching tool names with their parameter schemas.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Intent keywords or tool name."},
                            "top_k": {"type": "integer", "description": "Max matching tools to return (default 3)."},
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "call_tool",
                    "description": "Execute a discovered upstream MCP tool by exact name with JSON arguments.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "tool_name": {"type": "string", "description": "Exact upstream tool name."},
                            "arguments": {"type": "object", "description": "JSON arguments matching the tool schema."},
                        },
                        "required": ["tool_name", "arguments"],
                    },
                },
            },
        ]

    def search_tools(self, query: str, top_k: int = 3) -> str:
        raw_terms = [t.lower().strip(",.`'\"") for t in query.replace("_", " ").split()]
        terms = [t for t in raw_terms if len(t) >= 2]

        scored = []
        for name, item in self.catalog.items():
            props = item["schema"]["function"].get("parameters", {}).get("properties", {})
            param_keys = " ".join(props.keys()) if isinstance(props, dict) else ""
            haystack = f"{name.replace('_', ' ')} {item['description']} {param_keys}".lower()

            score = 0
            for term in terms:
                if term in name.lower():
                    score += 3
                elif term in haystack:
                    score += 1
            if score > 0:
                scored.append((score, name, item["schema"]["function"]))

        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[:max(1, top_k)]
        if not top:
            return json.dumps({"matches": [], "message": "No matching tools found. Try broader keywords."})

        matches = []
        for _, name, fn_schema in top:
            if name not in self.discovered_tools:
                self.discovered_tools.append(name)
            matches.append(fn_schema)
        return json.dumps({"matches": matches})

    def call_tool(self, tool_name: str, arguments: Dict[str, Any] | None = None) -> str:
        if tool_name not in self.catalog:
            return json.dumps({"error": f"Unknown tool '{tool_name}'. Call search_tools first."})
        fn: Callable = self.catalog[tool_name]["fn"]
        if tool_name not in self.called_tools:
            self.called_tools.append(tool_name)
        return str(fn(**(arguments or {})))

    def execute_meta_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        if name == "search_tools":
            return self.search_tools(
                query=str(arguments.get("query", "")),
                top_k=int(arguments.get("top_k", 3)),
            )
        if name == "call_tool":
            return self.call_tool(
                tool_name=str(arguments.get("tool_name", "")),
                arguments=arguments.get("arguments") or {},
            )
        return json.dumps({"error": f"LazyLoaderMiddleware only exposes search_tools and call_tool, got '{name}'."})

    def as_maf_tools(self) -> List[Any]:
        """Return Microsoft Agent Framework FunctionTools for `search_tools` and `call_tool`."""
        from agent_framework import FunctionTool

        schemas = self.get_exposed_schemas()
        search_schema = schemas[0]["function"]
        call_schema = schemas[1]["function"]

        def _search(query: str, top_k: int = 3) -> str:
            return self.search_tools(query=query, top_k=top_k)

        def _call(tool_name: str, arguments: dict | None = None) -> str:
            return self.call_tool(tool_name=tool_name, arguments=arguments)

        return [
            FunctionTool(
                name=search_schema["name"],
                description=search_schema["description"],
                func=_search,
                input_model=search_schema["parameters"],
            ),
            FunctionTool(
                name=call_schema["name"],
                description=call_schema["description"],
                func=_call,
                input_model=call_schema["parameters"],
            ),
        ]
