import asyncio
import glob as glob_mod
import json
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence

try:
    import tiktoken
except ImportError:
    tiktoken = None


DEFAULT_POLICY: Dict[str, Any] = {
    "version": "1.0",
    "team": "default",
    "environment": "dev",
    "token_budget_limit": 2000,
    "max_active_tools": 4,
    "avg_turns_for_cost_est": 3,
    "pricing": {
        "model": "gpt-4o",
        "input_cost_per_1m": 2.50,
        "output_cost_per_1m": 10.00,
    },
    "rbac": {
        "default_role": "app_dev",
        "admin_roles": ["sre_admin", "sec_admin"],
        "restricted_tools": [
            "kill_blocking_session",
            "revoke_compromised_sessions",
            "grant_jit_access",
        ],
    },
    "telemetry": {
        "enabled": True,
        "jsonl_path": "telemetry.jsonl",
    },
}


def load_policy(policy_path: Optional[str] = None) -> Dict[str, Any]:
    policy = json.loads(json.dumps(DEFAULT_POLICY))
    if policy_path and os.path.exists(policy_path):
        with open(policy_path, "r", encoding="utf-8-sig") as f:
            user_policy = json.load(f)
        for k, v in user_policy.items():
            if isinstance(v, dict) and isinstance(policy.get(k), dict):
                policy[k].update(v)
            else:
                policy[k] = v
    return policy


def count_tokens(text: str, model: str = "gpt-4o") -> int:
    if tiktoken is not None:
        try:
            enc = tiktoken.encoding_for_model(model)
        except KeyError:
            enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    return max(1, len(text) // 4)


def measure_schema_tokens(schemas: List[Dict[str, Any]], model: str = "gpt-4o") -> int:
    return count_tokens(json.dumps(schemas, separators=(",", ":")), model=model)


class TelemetryRecorder:
    """P0 Telemetry: Emits structured JSONL metrics for dashboards and FinOps tracking."""

    def __init__(self, enabled: bool = True, jsonl_path: str = "telemetry.jsonl"):
        self.enabled = enabled
        self.jsonl_path = jsonl_path

    def emit(self, event_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            **payload,
        }
        if self.enabled and self.jsonl_path:
            parent = os.path.dirname(self.jsonl_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self.jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        return record


def normalize_tool_schema(entry: Dict[str, Any]) -> Dict[str, Any]:
    if "function" in entry:
        return entry
    fn_block = {
        "name": entry["name"],
        "description": entry.get("description", ""),
        "parameters": entry.get("inputSchema", entry.get("parameters", {"type": "object", "properties": {}})),
    }
    return {"type": "function", "function": fn_block}


def load_schemas_from_json_data(raw_data: Any) -> List[Dict[str, Any]]:
    if isinstance(raw_data, dict):
        if isinstance(raw_data.get("tools"), list):
            raw_list = raw_data["tools"]
        else:
            raw_list = [raw_data]
    elif isinstance(raw_data, list):
        raw_list = raw_data
    else:
        raise ValueError("Tool schema JSON must be a list of tools or an object containing a 'tools' list.")
    return [normalize_tool_schema(entry) for entry in raw_list]


def resolve_tool_paths(paths_or_globs: Sequence[str]) -> List[str]:
    resolved: List[str] = []
    seen = set()
    for raw in paths_or_globs:
        for comma_part in raw.split(","):
            for part in comma_part.strip().split():
                if not part:
                    continue
                matches = sorted(glob_mod.glob(part, recursive=True))
                candidates = matches if matches else [part]
                for c in candidates:
                    norm = os.path.normpath(c)
                    if norm not in seen:
                        seen.add(norm)
                        resolved.append(c)
    return resolved


def load_schemas_from_paths(paths_or_globs: Sequence[str]) -> tuple[List[Dict[str, Any]], List[str]]:
    files = resolve_tool_paths(paths_or_globs)
    if not files:
        raise FileNotFoundError("No tool schema files matched the provided path(s).")
    schemas: List[Dict[str, Any]] = []
    loaded_files: List[str] = []
    for path in files:
        if not os.path.exists(path):
            raise FileNotFoundError(f"Tool schema file not found: {path}")
        with open(path, "r", encoding="utf-8-sig") as f:
            raw_data = json.load(f)
        schemas.extend(load_schemas_from_json_data(raw_data))
        loaded_files.append(path)
    return schemas, loaded_files


def _bloat_hint(schema: Dict[str, Any], model: str = "gpt-4o") -> str:
    fn = schema.get("function", schema)
    desc = fn.get("description", "") or ""
    params = fn.get("parameters", {}) or {}
    props = params.get("properties", {}) if isinstance(params, dict) else {}

    reasons: List[str] = []
    desc_tokens = count_tokens(desc, model=model) if desc else 0
    if desc_tokens > 40:
        reasons.append(f"long description ({desc_tokens} tok)")
    if isinstance(props, dict):
        if len(props) > 6:
            reasons.append(f"{len(props)} parameters")
        for pname, pdef in props.items():
            if isinstance(pdef, dict) and isinstance(pdef.get("enum"), list) and len(pdef["enum"]) > 8:
                reasons.append(f"large enum on '{pname}' ({len(pdef['enum'])} items)")
                break
    return ", ".join(reasons) if reasons else "OK"


@dataclass
class AuditReport:
    tool_count: int
    total_schema_tokens: int
    budget_limit: int
    status: str  # PASS, WARN, FAIL
    top_heaviest_tools: List[Dict[str, Any]]
    est_excess_cost_10k_runs: float


class MCPTokenAuditor:
    def __init__(self, budget_limit: int = 2000, model: str = "gpt-4o", input_cost_per_1m: float = 2.50):
        self.budget_limit = budget_limit
        self.model = model
        self.input_cost_per_1m = input_cost_per_1m

    def audit_schemas(self, schemas: List[Dict[str, Any]], avg_turns: int = 3) -> AuditReport:
        per_tool = []
        for s in schemas:
            fn = s.get("function", s)
            name = fn.get("name", "unknown")
            tok = measure_schema_tokens([s], model=self.model)
            per_tool.append({"name": name, "tokens": tok, "hint": _bloat_hint(s, model=self.model)})

        per_tool.sort(key=lambda x: x["tokens"], reverse=True)
        total_tokens = measure_schema_tokens(schemas, model=self.model) if schemas else 0

        if total_tokens <= int(self.budget_limit * 0.8):
            status = "PASS"
        elif total_tokens <= self.budget_limit:
            status = "WARN"
        else:
            status = "FAIL"

        excess_tokens = max(0, total_tokens - self.budget_limit)
        cost_10k = round(((excess_tokens * avg_turns) / 1_000_000) * self.input_cost_per_1m * 10_000, 2)

        return AuditReport(
            tool_count=len(schemas),
            total_schema_tokens=total_tokens,
            budget_limit=self.budget_limit,
            status=status,
            top_heaviest_tools=per_tool[:5],
            est_excess_cost_10k_runs=cost_10k,
        )


def compare_audit_reports(current: AuditReport, baseline: AuditReport) -> Dict[str, Any]:
    token_delta = current.total_schema_tokens - baseline.total_schema_tokens
    pct_delta = round((token_delta / baseline.total_schema_tokens) * 100, 1) if baseline.total_schema_tokens else 0.0
    return {
        "baseline_tokens": baseline.total_schema_tokens,
        "current_tokens": current.total_schema_tokens,
        "token_delta": token_delta,
        "pct_delta": pct_delta,
        "baseline_tool_count": baseline.tool_count,
        "current_tool_count": current.tool_count,
        "tool_count_delta": current.tool_count - baseline.tool_count,
        "cost_delta_10k_runs": round(current.est_excess_cost_10k_runs - baseline.est_excess_cost_10k_runs, 2),
    }


def format_audit_markdown(
    report: AuditReport,
    catalog_label: str,
    policy: Dict[str, Any],
    avg_turns: int = 3,
    comparison: Optional[Dict[str, Any]] = None,
) -> str:
    badge = {"PASS": "✅ PASS", "WARN": "⚠️ WARN", "FAIL": "❌ FAIL"}[report.status]
    lines = [
        f"## MCP Token Guard Audit — {badge}",
        "",
        f"- **Scope:** `{policy.get('team', 'default')}/{policy.get('environment', 'dev')}`",
        f"- **Catalog:** `{catalog_label}` ({report.tool_count} tools)",
        f"- **Total Schema Tokens:** **{report.total_schema_tokens:,}** / {report.budget_limit:,} budget",
        f"- **Est. Excess Spend (10k runs × {avg_turns} turns):** **${report.est_excess_cost_10k_runs:,.2f}**",
    ]
    if comparison is not None:
        sign = "+" if comparison["token_delta"] > 0 else ""
        pct_sign = "+" if comparison["pct_delta"] > 0 else ""
        tool_sign = "+" if comparison["tool_count_delta"] > 0 else ""
        lines.extend([
            "",
            "### Baseline Diff",
            "",
            "| Metric | Baseline | Current | Delta |",
            "| --- | ---: | ---: | ---: |",
            f"| Schema Tokens | {comparison['baseline_tokens']:,} | {comparison['current_tokens']:,} | {sign}{comparison['token_delta']:,} ({pct_sign}{comparison['pct_delta']}%) |",
            f"| Tool Count | {comparison['baseline_tool_count']} | {comparison['current_tool_count']} | {tool_sign}{comparison['tool_count_delta']} |",
        ])

    lines.extend([
        "",
        "### Top 5 Heaviest Tool Schemas",
        "",
        "| Tool Name | Schema Tokens | Bloat Hint |",
        "| --- | ---: | --- |",
    ])
    for item in report.top_heaviest_tools:
        lines.append(f"| `{item['name']}` | {item['tokens']:,} | {item.get('hint', 'OK')} |")

    if report.status == "FAIL":
        lines.extend([
            "",
            "> **Action Required:** Schema tokens exceed the budget limit. Trim verbose tool descriptions/enums or enable lazy loading via `LazyMCPProxy`.",
        ])
    elif report.status == "WARN":
        lines.extend([
            "",
            "> **Warning:** Schema tokens are above 80% of the budget limit.",
        ])
    lines.append("")
    return "\n".join(lines)


class LazyMCPProxy:
    """Drop-in Dynamic Lazy-Loading Proxy governed by policy config + telemetry."""

    def __init__(
        self,
        catalog_items: Dict[str, Dict[str, Any]],
        max_active_tools: int = 4,
        user_role: str = "app_dev",
        admin_roles: Optional[List[str]] = None,
        telemetry: Optional[TelemetryRecorder] = None,
        model: str = "gpt-4o",
    ):
        self.catalog = catalog_items
        self.max_active_tools = max_active_tools
        self.user_role = user_role
        self.admin_roles = set(admin_roles or ["sre_admin", "sec_admin"])
        self.telemetry = telemetry or TelemetryRecorder(enabled=False)
        self.model = model
        self.active_schemas: OrderedDict[str, Dict[str, Any]] = OrderedDict()
        self.loaded_tools_history: List[str] = []
        self.eviction_count: int = 0
        self.denied_loads_count: int = 0
        self.last_evicted_tool: Optional[str] = None
        self.last_denied_message: Optional[str] = None

    def _is_admin(self) -> bool:
        return self.user_role in self.admin_roles

    @classmethod
    def from_fastmcp(
        cls,
        mcp_instance: Any,
        policy: Optional[Dict[str, Any]] = None,
        user_role: Optional[str] = None,
        telemetry: Optional[TelemetryRecorder] = None,
    ) -> "LazyMCPProxy":
        pol = policy or DEFAULT_POLICY
        role = user_role or pol["rbac"]["default_role"]
        restricted_set = set(pol["rbac"].get("restricted_tools", []))
        model = pol.get("pricing", {}).get("model", "gpt-4o")

        catalog: Dict[str, Dict[str, Any]] = {}
        raw_tools = getattr(getattr(mcp_instance, "_tool_manager", None), "_tools", None)
        if raw_tools is not None:
            for name, tool_obj in raw_tools.items():
                fn = getattr(tool_obj, "fn", None) or getattr(tool_obj, "run", None)
                doc = (getattr(tool_obj, "description", None) or getattr(fn, "__doc__", "") or "").strip()
                params = getattr(tool_obj, "parameters", None) or {"type": "object", "properties": {}}
                openai_schema = {
                    "type": "function",
                    "function": {"name": name, "description": doc, "parameters": params},
                }
                catalog[name] = {
                    "name": name,
                    "description": doc,
                    "fn": fn or (lambda _n=name, **kw: f"{_n} executed with {kw}"),
                    "schema": openai_schema,
                    "restricted_to_admin": name in restricted_set,
                }
        else:
            try:
                tools = asyncio.run(mcp_instance.list_tools(run_middleware=False))
            except RuntimeError:
                # Fallback when already running inside an event loop.
                loop = asyncio.new_event_loop()
                try:
                    tools = loop.run_until_complete(mcp_instance.list_tools(run_middleware=False))
                finally:
                    loop.close()
            except AttributeError as exc:
                raise RuntimeError("Unable to inspect FastMCP tools via list_tools().") from exc

            for tool_obj in tools:
                name = getattr(tool_obj, "name", None)
                if not name:
                    continue
                fn = getattr(tool_obj, "fn", None) or getattr(tool_obj, "run", None)
                doc = (getattr(tool_obj, "description", None) or getattr(fn, "__doc__", "") or "").strip()
                params = getattr(tool_obj, "parameters", None) or {"type": "object", "properties": {}}
                openai_schema = {
                    "type": "function",
                    "function": {"name": name, "description": doc, "parameters": params},
                }
                catalog[name] = {
                    "name": name,
                    "description": doc,
                    "fn": fn or (lambda _n=name, **kw: f"{_n} executed with {kw}"),
                    "schema": openai_schema,
                    "restricted_to_admin": name in restricted_set,
                }

        if not catalog:
            raise RuntimeError("Unable to inspect tools from FastMCP instance.")

        return cls(
            catalog_items=catalog,
            max_active_tools=int(pol.get("max_active_tools", 4)),
            user_role=role,
            admin_roles=pol["rbac"].get("admin_roles", ["sre_admin", "sec_admin"]),
            telemetry=telemetry,
            model=model,
        )

    @classmethod
    def from_json_file(
        cls,
        json_path: str,
        policy: Optional[Dict[str, Any]] = None,
        user_role: Optional[str] = None,
        telemetry: Optional[TelemetryRecorder] = None,
    ) -> "LazyMCPProxy":
        pol = policy or DEFAULT_POLICY
        role = user_role or pol["rbac"]["default_role"]
        restricted_set = set(pol["rbac"].get("restricted_tools", []))
        model = pol.get("pricing", {}).get("model", "gpt-4o")

        with open(json_path, "r", encoding="utf-8-sig") as f:
            raw_list = json.load(f)

        catalog: Dict[str, Dict[str, Any]] = {}
        for entry in raw_list:
            if "function" in entry:
                fn_block = entry["function"]
                schema = entry
            else:
                fn_block = {
                    "name": entry["name"],
                    "description": entry.get("description", ""),
                    "parameters": entry.get("inputSchema", entry.get("parameters", {"type": "object", "properties": {}})),
                }
                schema = {"type": "function", "function": fn_block}

            name = fn_block["name"]
            desc = fn_block.get("description", "").strip()
            catalog[name] = {
                "name": name,
                "description": desc,
                "fn": lambda _n=name, **kw: f"[Executed] {_n} with {kw}",
                "schema": schema,
                "restricted_to_admin": name in restricted_set,
            }

        return cls(
            catalog_items=catalog,
            max_active_tools=int(pol.get("max_active_tools", 4)),
            user_role=role,
            admin_roles=pol["rbac"].get("admin_roles", ["sre_admin", "sec_admin"]),
            telemetry=telemetry,
            model=model,
        )

    def get_all_full_schemas(self) -> List[Dict[str, Any]]:
        return [item["schema"] for item in self.catalog.values()]

    def get_active_lazy_schemas(self) -> List[Dict[str, Any]]:
        meta_tools = [
            {
                "type": "function",
                "function": {
                    "name": "search_tools",
                    "description": "Search available enterprise MCP tools by keyword or domain. Returns tool names and summaries.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Keywords describing the needed capability."}
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "load_tool",
                    "description": "Hydrate the full JSON schema for a specific tool found via search_tools.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "tool_name": {"type": "string", "description": "Exact tool name to load."}
                        },
                        "required": ["tool_name"],
                    },
                },
            },
        ]
        return meta_tools + list(self.active_schemas.values())

    def search_tools(self, query: str) -> str:
        terms = [t.lower().strip(",.") for t in query.split() if len(t.strip(",.")) >= 2]
        matches = []
        hidden_admin_count = 0
        for name, item in self.catalog.items():
            haystack = f"{name.replace('_', ' ')} {item['description']}".lower()
            score = sum(1 for term in terms if term in haystack)
            if score > 0:
                if item["restricted_to_admin"] and not self._is_admin():
                    hidden_admin_count += 1
                    continue
                matches.append((score, name, item["description"]))

        matches.sort(key=lambda x: x[0], reverse=True)
        top_matches = matches[:5]
        if not top_matches:
            if hidden_admin_count > 0:
                msg = f"RBAC Policy Notice: {hidden_admin_count} matching tool(s) are restricted from role '{self.user_role}' and hidden from discovery."
                self.last_denied_message = msg
                return msg
            return "No matching tools found. Try broader keywords such as 'sql', 'incident', 'aks', 'entra', or 'teams'."

        lines = [f"- {name}: {desc}" for _, name, desc in top_matches]
        if hidden_admin_count > 0:
            lines.append(f"(Note: {hidden_admin_count} restricted admin tool(s) hidden for role '{self.user_role}'.)")
        return "Matching tools (call `load_tool` to unlock schema):\n" + "\n".join(lines)

    def load_tool(self, tool_name: str) -> str:
        if tool_name not in self.catalog:
            return f"Error: Tool '{tool_name}' does not exist."

        item = self.catalog[tool_name]
        if item["restricted_to_admin"] and not self._is_admin():
            self.denied_loads_count += 1
            msg = f"RBAC Denied: Role '{self.user_role}' is not authorized to load restricted tool '{tool_name}'."
            self.last_denied_message = msg
            self.telemetry.emit("tool_load_denied", {
                "role": self.user_role,
                "tool_name": tool_name,
                "denied_loads_total": self.denied_loads_count,
            })
            return msg

        if tool_name in self.active_schemas:
            self.active_schemas.move_to_end(tool_name)
        else:
            self.active_schemas[tool_name] = item["schema"]
            self.loaded_tools_history.append(tool_name)

        evicted_msg = ""
        if len(self.active_schemas) > self.max_active_tools:
            evicted_name, _ = self.active_schemas.popitem(last=False)
            self.eviction_count += 1
            self.last_evicted_tool = evicted_name
            evicted_msg = f" (Evicted oldest tool '{evicted_name}' to enforce cap of {self.max_active_tools}.)"

        active_tokens = measure_schema_tokens(self.get_active_lazy_schemas(), model=self.model)
        self.telemetry.emit("tool_loaded", {
            "role": self.user_role,
            "tool_name": tool_name,
            "active_tools": list(self.active_schemas.keys()),
            "active_schema_tokens": active_tokens,
            "eviction_count": self.eviction_count,
        })
        return f"Tool '{tool_name}' schema loaded into active context. You may now call `{tool_name}`.{evicted_msg}"

    def execute_tool(self, tool_name: str, arguments: Dict[str, Any], enforce_lazy: bool = True) -> str:
        if tool_name == "search_tools":
            return self.search_tools(arguments.get("query", ""))
        if tool_name == "load_tool":
            return self.load_tool(arguments.get("tool_name", ""))

        if tool_name not in self.catalog:
            return f"Error: Unknown tool '{tool_name}'."

        item = self.catalog[tool_name]
        if item["restricted_to_admin"] and not self._is_admin():
            self.denied_loads_count += 1
            msg = f"RBAC Execution Blocked: Role '{self.user_role}' cannot execute '{tool_name}'."
            self.last_denied_message = msg
            return msg

        if enforce_lazy and tool_name not in self.active_schemas:
            return f"Policy Violation: Tool '{tool_name}' must be loaded via `load_tool` before execution."

        t0 = time.perf_counter()
        fn: Callable = item["fn"]
        result = str(fn(**arguments))
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        self.telemetry.emit("tool_executed", {
            "role": self.user_role,
            "tool_name": tool_name,
            "duration_ms": elapsed_ms,
        })
        return result


def run_real_fastmcp_agent_loop(
    mcp_instance: Any,
    user_prompt: str,
    policy: Dict[str, Any],
    user_role: Optional[str] = None,
    telemetry: Optional[TelemetryRecorder] = None,
) -> Dict[str, Any]:
    proxy = LazyMCPProxy.from_fastmcp(mcp_instance, policy=policy, user_role=user_role, telemetry=telemetry)
    api_key = os.getenv("AZURE_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT") or policy.get("pricing", {}).get("model", "gpt-4o")

    if api_key:
        try:
            if endpoint:
                from openai import AzureOpenAI
                client = AzureOpenAI(
                    azure_endpoint=endpoint,
                    api_key=api_key,
                    api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
                )
            else:
                from openai import OpenAI
                client = OpenAI(api_key=api_key)

            messages: List[Dict[str, Any]] = [
                {
                    "role": "system",
                    "content": (
                        "You are an enterprise SRE assistant. Call `search_tools` to discover tools, "
                        "`load_tool` to hydrate exact schemas, and then call the needed tools."
                    ),
                },
                {"role": "user", "content": user_prompt},
            ]
            total_prompt_tokens = 0
            total_completion_tokens = 0
            turns = 0
            while turns < 6:
                turns += 1
                resp = client.chat.completions.create(
                    model=deployment,
                    messages=messages,
                    tools=proxy.get_active_lazy_schemas(),
                    temperature=0,
                )
                if resp.usage:
                    total_prompt_tokens += resp.usage.prompt_tokens
                    total_completion_tokens += resp.usage.completion_tokens
                msg = resp.choices[0].message
                messages.append(msg.model_dump())
                if not msg.tool_calls:
                    return {
                        "mode": "live_llm",
                        "model": deployment,
                        "turns": turns,
                        "prompt_tokens": total_prompt_tokens,
                        "completion_tokens": total_completion_tokens,
                        "final_answer": msg.content,
                        "loaded_tools": proxy.loaded_tools_history,
                    }
                for tc in msg.tool_calls:
                    args = json.loads(tc.function.arguments or "{}")
                    out = proxy.execute_tool(tc.function.name, args, enforce_lazy=True)
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
        except Exception as exc:
            exec_res = proxy.execute_tool("query_sql_metrics", {"server_name": "sql-prod-01", "database_name": "orders-db"}, enforce_lazy=False)
            return {
                "mode": "local_fastmcp_fallback",
                "note": f"Live LLM call fell back to local FastMCP execution ({exc})",
                "sample_fastmcp_output": exec_res,
                "loaded_tools": proxy.loaded_tools_history,
            }

    proxy.execute_tool("search_tools", {"query": "database cpu incident teams"})
    proxy.execute_tool("load_tool", {"tool_name": "query_sql_metrics"})
    proxy.execute_tool("load_tool", {"tool_name": "create_incident"})
    proxy.execute_tool("load_tool", {"tool_name": "post_teams_alert"})
    sql_out = proxy.execute_tool("query_sql_metrics", {"server_name": "sql-prod-01", "database_name": "orders-db"})
    inc_out = proxy.execute_tool("create_incident", {"title": "Orders DB Slow", "severity": "SEV2", "service_name": "OrdersService", "summary": "High CPU"})
    msg_out = proxy.execute_tool("post_teams_alert", {"channel_name": "sre-alerts", "severity": "SEV2", "title": "Orders DB Alert", "message": "CPU 94%"})
    return {
        "mode": "local_fastmcp_runtime",
        "loaded_tools": proxy.loaded_tools_history,
        "outputs": [sql_out, inc_out, msg_out],
    }