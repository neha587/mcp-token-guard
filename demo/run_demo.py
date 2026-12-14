"""End-to-end Corporate Travel & Expense Concierge demo: Baseline vs. Lazy-Loader Proxy."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from demo.export_manifest import export_travel_manifest  # noqa: E402
from demo.lazy_loader_proxy import LazyLoadingMCPProxy  # noqa: E402
from demo.payload_inspector import PayloadInspector  # noqa: E402
from demo.travel_mcp_server import mcp  # noqa: E402
from mcp_token_guard import MCPTokenAuditor  # noqa: E402

console = Console()

DEMO_TURNS = [
    "Hi! What can you help me with for upcoming business trips?",
    "Use `calculate_per_diem` to check the meal allowance for 4 days in London, UK.",
    "Search flights from BLR to SEA next Tuesday (2026-12-22) and check our corporate travel policy for international flights.",
    "Great, thanks! Summarize my options.",
]

SYSTEM_PROMPT_BASELINE = (
    "You are a Corporate Travel & Expense Concierge. "
    "Use the available tools to answer employee travel, policy, and expense questions."
)

SYSTEM_PROMPT_PROXY = (
    "You are a Corporate Travel & Expense Concierge. "
    "Your tools are behind a lazy-loading MCP proxy to minimize token bloat. "
    "When you need a tool, first call `search_tools` to discover its name and schema, "
    "then call `call_tool` with the exact `tool_name` and `arguments`."
)


def _create_live_client() -> tuple[Any, str] | None:
    api_key = os.getenv("AZURE_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT") or "gpt-4o"
    if endpoint:
        from openai import AzureOpenAI
        client = AzureOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        )
        return client, deployment
    from openai import OpenAI
    return OpenAI(api_key=api_key), deployment


def _run_live_mode(
    client: Any,
    model: str,
    proxy: LazyLoadingMCPProxy,
    inspector: PayloadInspector,
    use_proxy: bool,
) -> List[str]:
    mode_label = "proxy" if use_proxy else "baseline"
    tools_payload = proxy.get_proxy_schemas() if use_proxy else proxy.get_all_full_schemas()
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT_PROXY if use_proxy else SYSTEM_PROMPT_BASELINE}
    ]
    answers: List[str] = []

    for turn_idx, user_prompt in enumerate(DEMO_TURNS, start=1):
        messages.append({"role": "user", "content": user_prompt})
        invoked: List[str] = []
        for _ in range(5):
            inspector.inspect_request(
                mode=mode_label,
                turn=turn_idx,
                user_prompt=user_prompt,
                messages=messages,
                tools=tools_payload,
                tools_invoked=invoked,
            )
            resp = client.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools_payload,
                temperature=0,
            )
            msg = resp.choices[0].message
            messages.append(msg.model_dump())
            if not msg.tool_calls:
                answers.append(msg.content or "")
                break
            for tc in msg.tool_calls:
                args = json.loads(tc.function.arguments or "{}")
                if use_proxy:
                    out = proxy.execute_proxy_tool(tc.function.name, args)
                    invoked.append(f"{tc.function.name}({args.get('tool_name', args.get('query', ''))})")
                else:
                    out = proxy.call_tool(tc.function.name, args)
                    invoked.append(tc.function.name)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
    return answers


def _run_local_simulation(
    proxy: LazyLoadingMCPProxy,
    inspector: PayloadInspector,
    use_proxy: bool,
) -> List[str]:
    mode_label = "proxy" if use_proxy else "baseline"
    tools_payload = proxy.get_proxy_schemas() if use_proxy else proxy.get_all_full_schemas()
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT_PROXY if use_proxy else SYSTEM_PROMPT_BASELINE}
    ]
    answers: List[str] = []

    # Turn 1: Greeting (0 tool calls)
    messages.append({"role": "user", "content": DEMO_TURNS[0]})
    inspector.inspect_request(mode_label, 1, DEMO_TURNS[0], messages, tools_payload, [])
    ans1 = "I can help search corporate flights and hotels, check travel policy, calculate per-diem allowances, and submit expense claims."
    messages.append({"role": "assistant", "content": ans1})
    answers.append(ans1)

    # Turn 2: Explicit tool name in prompt ("Use calculate_per_diem...")
    messages.append({"role": "user", "content": DEMO_TURNS[1]})
    if not use_proxy:
        inspector.inspect_request(mode_label, 2, DEMO_TURNS[1], messages, tools_payload, ["calculate_per_diem"])
        tc_id = "call_per_diem_1"
        messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": tc_id, "type": "function", "function": {"name": "calculate_per_diem", "arguments": '{"city":"London","country_code":"GB","trip_days":4}'}}],
        })
        out = proxy.call_tool("calculate_per_diem", {"city": "London", "country_code": "GB", "trip_days": 4})
        messages.append({"role": "tool", "tool_call_id": tc_id, "content": out})
        inspector.inspect_request(mode_label, 2, DEMO_TURNS[1], messages, tools_payload, ["calculate_per_diem"])
        ans2 = f"London per-diem result: {out}"
        messages.append({"role": "assistant", "content": ans2})
        answers.append(ans2)
    else:
        inspector.inspect_request(mode_label, 2, DEMO_TURNS[1], messages, tools_payload, ["search_tools(calculate_per_diem)"])
        s_out = proxy.execute_proxy_tool("search_tools", {"query": "calculate_per_diem", "top_k": 1})
        messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "call_s2", "type": "function", "function": {"name": "search_tools", "arguments": '{"query":"calculate_per_diem","top_k":1}'}}],
        })
        messages.append({"role": "tool", "tool_call_id": "call_s2", "content": s_out})

        inspector.inspect_request(mode_label, 2, DEMO_TURNS[1], messages, tools_payload, ["call_tool(calculate_per_diem)"])
        c_out = proxy.execute_proxy_tool("call_tool", {"tool_name": "calculate_per_diem", "arguments": {"city": "London", "country_code": "GB", "trip_days": 4}})
        messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "call_c2", "type": "function", "function": {"name": "call_tool", "arguments": '{"tool_name":"calculate_per_diem","arguments":{"city":"London","country_code":"GB","trip_days":4}}'}}],
        })
        messages.append({"role": "tool", "tool_call_id": "call_c2", "content": c_out})

        inspector.inspect_request(mode_label, 2, DEMO_TURNS[1], messages, tools_payload, ["calculate_per_diem"])
        ans2 = f"London per-diem result: {c_out}"
        messages.append({"role": "assistant", "content": ans2})
        answers.append(ans2)

    # Turn 3: Multi-tool flight search + policy check
    messages.append({"role": "user", "content": DEMO_TURNS[2]})
    if not use_proxy:
        inspector.inspect_request(mode_label, 3, DEMO_TURNS[2], messages, tools_payload, ["search_flights", "check_travel_policy"])
        f_out = proxy.call_tool("search_flights", {"origin_airport": "BLR", "destination_airport": "SEA", "departure_date": "2026-12-22"})
        p_out = proxy.call_tool("check_travel_policy", {"trip_type": "international", "advance_booking_days": 8, "flight_duration_hours": 16.5, "requested_cabin": "economy"})
        messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "call_f3", "type": "function", "function": {"name": "search_flights", "arguments": '{"origin_airport":"BLR","destination_airport":"SEA","departure_date":"2026-12-22"}'}},
                {"id": "call_p3", "type": "function", "function": {"name": "check_travel_policy", "arguments": '{"trip_type":"international","advance_booking_days":8,"flight_duration_hours":16.5}'}},
            ],
        })
        messages.append({"role": "tool", "tool_call_id": "call_f3", "content": f_out})
        messages.append({"role": "tool", "tool_call_id": "call_p3", "content": p_out})
        inspector.inspect_request(mode_label, 3, DEMO_TURNS[2], messages, tools_payload, ["search_flights", "check_travel_policy"])
        ans3 = f"Flights: {f_out} | Policy: {p_out}"
        messages.append({"role": "assistant", "content": ans3})
        answers.append(ans3)
    else:
        inspector.inspect_request(mode_label, 3, DEMO_TURNS[2], messages, tools_payload, ["search_tools(flights policy)"])
        s_out = proxy.execute_proxy_tool("search_tools", {"query": "search flights international travel policy", "top_k": 2})
        messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "call_s3", "type": "function", "function": {"name": "search_tools", "arguments": '{"query":"search flights international travel policy","top_k":2}'}}],
        })
        messages.append({"role": "tool", "tool_call_id": "call_s3", "content": s_out})

        inspector.inspect_request(mode_label, 3, DEMO_TURNS[2], messages, tools_payload, ["call_tool(search_flights, check_travel_policy)"])
        f_out = proxy.execute_proxy_tool("call_tool", {"tool_name": "search_flights", "arguments": {"origin_airport": "BLR", "destination_airport": "SEA", "departure_date": "2026-12-22"}})
        p_out = proxy.execute_proxy_tool("call_tool", {"tool_name": "check_travel_policy", "arguments": {"trip_type": "international", "advance_booking_days": 8, "flight_duration_hours": 16.5, "requested_cabin": "economy"}})
        messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "call_cf3", "type": "function", "function": {"name": "call_tool", "arguments": '{"tool_name":"search_flights","arguments":{"origin_airport":"BLR","destination_airport":"SEA","departure_date":"2026-12-22"}}'}},
                {"id": "call_cp3", "type": "function", "function": {"name": "call_tool", "arguments": '{"tool_name":"check_travel_policy","arguments":{"trip_type":"international","advance_booking_days":8,"flight_duration_hours":16.5}}'}},
            ],
        })
        messages.append({"role": "tool", "tool_call_id": "call_cf3", "content": f_out})
        messages.append({"role": "tool", "tool_call_id": "call_cp3", "content": p_out})
        inspector.inspect_request(mode_label, 3, DEMO_TURNS[2], messages, tools_payload, ["search_flights", "check_travel_policy"])
        ans3 = f"Flights: {f_out} | Policy: {p_out}"
        messages.append({"role": "assistant", "content": ans3})
        answers.append(ans3)

    # Turn 4: Follow-up summary (0 new tools)
    messages.append({"role": "user", "content": DEMO_TURNS[3]})
    inspector.inspect_request(mode_label, 4, DEMO_TURNS[3], messages, tools_payload, [])
    ans4 = "Summary: London per diem is $402.50 for 4 days (prorated). BLR->SEA preferred flights start at $1,240 (DL-104), and manager sign-off applies if booked <14 days out."
    messages.append({"role": "assistant", "content": ans4})
    answers.append(ans4)

    return answers


def run_benchmark(mode: str = "auto", budget: int = 2000, model: str = "gpt-4o", input_cost_per_1m: float = 2.50) -> Dict[str, Any]:
    manifest_path = Path(__file__).resolve().parent / "tools_manifest.json"
    schemas = export_travel_manifest(manifest_path)

    auditor = MCPTokenAuditor(budget_limit=budget, model=model, input_cost_per_1m=input_cost_per_1m)
    audit_report = auditor.audit_schemas(schemas, avg_turns=4)

    proxy_base = LazyLoadingMCPProxy.from_fastmcp(mcp)
    proxy_lazy = LazyLoadingMCPProxy.from_fastmcp(mcp)
    inspector = PayloadInspector(model=model)

    live_client = _create_live_client() if mode in ("auto", "live") else None
    if mode == "live" and live_client is None:
        raise RuntimeError("Live mode requested, but OPENAI_API_KEY / AZURE_OPENAI_API_KEY is not set.")

    used_live = live_client is not None
    if used_live:
        client, deployment = live_client
        _run_live_mode(client, deployment, proxy_base, inspector, use_proxy=False)
        _run_live_mode(client, deployment, proxy_lazy, inspector, use_proxy=True)
    else:
        _run_local_simulation(proxy_base, inspector, use_proxy=False)
        _run_local_simulation(proxy_lazy, inspector, use_proxy=True)

    base_schema_tok = inspector.total_schema_tokens("baseline")
    lazy_schema_tok = inspector.total_schema_tokens("proxy")
    base_in_tok = inspector.total_input_tokens("baseline")
    lazy_in_tok = inspector.total_input_tokens("proxy")

    schema_pct_saved = round((1 - lazy_schema_tok / base_schema_tok) * 100, 1) if base_schema_tok else 0.0
    total_pct_saved = round((1 - lazy_in_tok / base_in_tok) * 100, 1) if base_in_tok else 0.0

    cost_base_10k = round(((base_in_tok / 1_000_000) * input_cost_per_1m) * 10_000, 2)
    cost_lazy_10k = round(((lazy_in_tok / 1_000_000) * input_cost_per_1m) * 10_000, 2)

    return {
        "execution_mode": "live_llm" if used_live else "local_simulation",
        "tool_count": len(schemas),
        "audit_report": audit_report,
        "snapshots": inspector.snapshots,
        "baseline_schema_tokens": base_schema_tok,
        "proxy_schema_tokens": lazy_schema_tok,
        "baseline_total_input_tokens": base_in_tok,
        "proxy_total_input_tokens": lazy_in_tok,
        "schema_pct_saved": schema_pct_saved,
        "total_pct_saved": total_pct_saved,
        "cost_base_10k": cost_base_10k,
        "cost_lazy_10k": cost_lazy_10k,
        "cost_saved_10k": round(cost_base_10k - cost_lazy_10k, 2),
        "manifest_path": str(manifest_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Corporate Travel & Expense MCP Token Guard Demo.")
    parser.add_argument("--mode", choices=["auto", "local", "live"], default="auto", help="Execution mode")
    parser.add_argument("--budget", type=int, default=2000, help="CI token budget limit")
    parser.add_argument("--model", default="gpt-4o", help="Tokenizer model")
    args = parser.parse_args()

    res = run_benchmark(mode=args.mode, budget=args.budget, model=args.model)
    rep = res["audit_report"]

    console.print(Panel.fit(
        f"[bold white]Act 1: Shift-Left CI Gate (tools_manifest.json)[/bold white]\n"
        f"Catalog: [cyan]{res['tool_count']} Corporate Travel & Expense tools[/cyan]\n"
        f"Upfront Schema Tokens: [bold red]{rep.total_schema_tokens:,}[/bold red] | Budget: [bold]{rep.budget_limit:,}[/bold] | Verdict: [bold red]{rep.status}[/bold red]",
        border_style="red",
    ))

    turn_table = Table(title="Act 2: Wire-Level Payload Proof (Per LLM Request)", show_lines=True)
    turn_table.add_column("Turn", justify="center", style="bold")
    turn_table.add_column("Prompt Snippet", max_width=38)
    turn_table.add_column("Mode")
    turn_table.add_column("Tools Sent", justify="right")
    turn_table.add_column("Schema Tokens", justify="right", style="yellow")
    turn_table.add_column("Msg Tokens", justify="right")
    turn_table.add_column("Total Input", justify="right", style="bold")

    for s in res["snapshots"]:
        snippet = (s.user_prompt[:35] + "...") if len(s.user_prompt) > 35 else s.user_prompt
        mode_style = "[red]Baseline (All 22)[/red]" if s.mode == "baseline" else "[green]Proxy (2 static)[/green]"
        turn_table.add_row(
            str(s.turn),
            snippet,
            mode_style,
            str(s.exposed_tool_count),
            f"{s.schema_tokens:,}",
            f"{s.message_tokens:,}",
            f"{s.total_input_tokens:,}",
        )
    console.print(turn_table)

    summary_table = Table(title=f"Act 3: 4-Turn Session Comparison ({res['execution_mode']})", show_lines=True)
    summary_table.add_column("Metric", style="bold")
    summary_table.add_column("Baseline (Direct MCP)", justify="right", style="red")
    summary_table.add_column("Token-Guard Proxy", justify="right", style="green")
    summary_table.add_column("Savings", justify="right", style="bold cyan")

    summary_table.add_row(
        "Cumulative Tool-Schema Tokens",
        f"{res['baseline_schema_tokens']:,}",
        f"{res['proxy_schema_tokens']:,}",
        f"-{res['schema_pct_saved']}%",
    )
    summary_table.add_row(
        "Total Input Tokens (Messages + Tools)",
        f"{res['baseline_total_input_tokens']:,}",
        f"{res['proxy_total_input_tokens']:,}",
        f"-{res['total_pct_saved']}%",
    )
    summary_table.add_row(
        "Input Cost / 10,000 Sessions (GPT-4o)",
        f"${res['cost_base_10k']:,.2f}",
        f"${res['cost_lazy_10k']:,.2f}",
        f"Saves ${res['cost_saved_10k']:,.2f}",
    )
    console.print(summary_table)

    console.print(Panel(
        "[bold]Key Takeaway for Leadership:[/bold]\n"
        "• Even on Turn 1 (a pure greeting) and Turn 2 (where `calculate_per_diem` is explicitly named in the prompt),\n"
        "  Baseline Mode still serializes [bold red]all 22 tool schemas[/bold red] into the LLM request.\n"
        "• Token-Guard Proxy keeps the top-level tool array fixed at [bold green]2 meta-tools[/bold green] (`search_tools` + `call_tool`),\n"
        f"  cutting cumulative schema tokens by [bold cyan]{res['schema_pct_saved']}%[/bold cyan] and total input tokens by [bold cyan]{res['total_pct_saved']}%[/bold cyan].",
        border_style="green",
    ))


if __name__ == "__main__":
    main()
