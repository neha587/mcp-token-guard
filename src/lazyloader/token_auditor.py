"""Static CI token counting, schema auditing, baseline diffing, and Markdown reporting."""

from __future__ import annotations

import glob as glob_mod
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

try:
    import tiktoken
except ImportError:
    tiktoken = None


DEFAULT_POLICY: Dict[str, Any] = {
    "version": "1.0",
    "team": "default",
    "environment": "dev",
    "token_budget_limit": 2000,
    "avg_turns_for_cost_est": 3,
    "pricing": {
        "model": "gpt-4o",
        "input_cost_per_1m": 2.50,
        "output_cost_per_1m": 10.00,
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
    if not schemas:
        return 0
    return count_tokens(json.dumps(schemas, separators=(",", ":")), model=model)


def normalize_tool_schema(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize either OpenAI tool JSON or MCP tools/list JSON into OpenAI function format."""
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
        raw_list = raw_data["tools"] if isinstance(raw_data.get("tools"), list) else [raw_data]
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


class TokenAuditor:
    """Measures tool-schema token footprints and evaluates budget compliance."""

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
        total_tokens = measure_schema_tokens(schemas, model=self.model)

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
            "> **Action Required:** Schema tokens exceed the budget limit. Trim verbose descriptions/enums or wrap your MCP server with `LazyLoaderMiddleware`.",
        ])
    elif report.status == "WARN":
        lines.extend([
            "",
            "> **Warning:** Schema tokens are above 80% of the budget limit.",
        ])
    lines.append("")
    return "\n".join(lines)
