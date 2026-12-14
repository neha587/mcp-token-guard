"""Static-surface Lazy-Loading MCP Proxy exposing only search_tools + call_tool."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable, Dict, List


class LazyLoadingMCPProxy:
    """
    Middleware proxy sitting between an AI agent and an upstream MCP server.

    Unlike standard MCP hosts that serialize all N tool schemas into every LLM call,
    this proxy exposes ONLY 2 static meta-tools (`search_tools` and `call_tool`),
    keeping the top-level `tools` array constant (prompt-cache friendly) while
    loading individual tool schemas on demand inside tool-call responses.
    """

    def __init__(self, catalog: Dict[str, Dict[str, Any]]):
        self.catalog = catalog
        self.discovered_tools: List[str] = []
        self.called_tools: List[str] = []

    @classmethod
    def from_fastmcp(cls, mcp_instance: Any) -> "LazyLoadingMCPProxy":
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
            try:
                tools = asyncio.run(mcp_instance.list_tools(run_middleware=False))
            except RuntimeError:
                loop = asyncio.new_event_loop()
                try:
                    tools = loop.run_until_complete(mcp_instance.list_tools(run_middleware=False))
                finally:
                    loop.close()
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
            raise RuntimeError("No tools found on FastMCP instance.")
        return cls(catalog=catalog)

    def get_all_full_schemas(self) -> List[Dict[str, Any]]:
        """Baseline mode: every tool schema is sent on every turn."""
        return [item["schema"] for item in self.catalog.values()]

    def get_proxy_schemas(self) -> List[Dict[str, Any]]:
        """Token-Guard Proxy mode: static 2-tool surface sent to the LLM."""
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
            return json.dumps({"matches": [], "message": "No matching tools found. Try broader travel/expense keywords."})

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
        args = arguments or {}
        if tool_name not in self.called_tools:
            self.called_tools.append(tool_name)
        return str(fn(**args))

    def execute_proxy_tool(self, name: str, arguments: Dict[str, Any]) -> str:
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
        return json.dumps({"error": f"Proxy only exposes search_tools and call_tool, got '{name}'."})
