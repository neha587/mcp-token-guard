"""
Travel Agent WITH LazyLoaderMiddleware.

Shows the 3-step integration:
  1. Wrap the MCP server:      middleware = LazyLoaderMiddleware.from_mcp_server(mcp)
  2. Expose only 2 meta-tools: tools = middleware.get_exposed_schemas()
  3. Route tool calls:         middleware.execute_meta_tool(name, args)
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from lazyloader import LazyLoaderMiddleware, PayloadInspector  # noqa: E402
from travel_agent import DEMO_PROMPTS  # noqa: E402
from travel_agent.travel_mcp_server import mcp  # noqa: E402

SYSTEM_PROMPT = (
    "You are a Corporate Travel & Expense Concierge. "
    "Your tools are behind LazyLoaderMiddleware to prevent token bloat. "
    "First call `search_tools` to discover the needed tool schema, then call `call_tool`."
)


def run_agent_with_lazyloader(
    inspector: PayloadInspector | None = None,
    use_live_llm: bool = False,
) -> PayloadInspector:
    """Run the exact same 4-turn conversation through LazyLoaderMiddleware (only 2 tools exposed)."""
    inspector = inspector or PayloadInspector(model="gpt-4o")

    # -----------------------------------------------------------------------
    # LAZYLOADER INTEGRATION (Step 1 & Step 2)
    # -----------------------------------------------------------------------
    middleware = LazyLoaderMiddleware.from_mcp_server(mcp)
    exposed_2_tools = middleware.get_exposed_schemas()  # Only search_tools + call_tool

    messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]

    if use_live_llm:
        api_key = os.getenv("AZURE_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("Set OPENAI_API_KEY or AZURE_OPENAI_API_KEY to run in live mode.")
        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT") or "gpt-4o"
        if endpoint:
            from openai import AzureOpenAI
            client: Any = AzureOpenAI(
                azure_endpoint=endpoint,
                api_key=api_key,
                api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            )
        else:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)

        for turn, prompt in enumerate(DEMO_PROMPTS, start=1):
            messages.append({"role": "user", "content": prompt})
            invoked: List[str] = []
            for _ in range(5):
                inspector.record_request("with_lazyloader", turn, prompt, messages, exposed_2_tools, invoked)
                resp = client.chat.completions.create(model=deployment, messages=messages, tools=exposed_2_tools, temperature=0)
                msg = resp.choices[0].message
                messages.append(msg.model_dump())
                if not msg.tool_calls:
                    break
                for tc in msg.tool_calls:
                    args = json.loads(tc.function.arguments or "{}")
                    # LAZYLOADER INTEGRATION (Step 3): route through middleware
                    out = middleware.execute_meta_tool(tc.function.name, args)
                    invoked.append(tc.function.name)
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
        return inspector

    # Deterministic local run showing the exact outbound wire payloads per turn
    # Turn 1: Greeting (0 tools needed, only 2 tiny meta-tools sent)
    messages.append({"role": "user", "content": DEMO_PROMPTS[0]})
    inspector.record_request("with_lazyloader", 1, DEMO_PROMPTS[0], messages, exposed_2_tools, [])
    messages.append({"role": "assistant", "content": "I can help with flights, hotels, travel policy, per-diem, and expenses."})

    # Turn 2: `search_tools("calculate_per_diem")` -> `call_tool("calculate_per_diem", ...)`
    messages.append({"role": "user", "content": DEMO_PROMPTS[1]})
    inspector.record_request("with_lazyloader", 2, DEMO_PROMPTS[1], messages, exposed_2_tools, ["search_tools"])
    s_out = middleware.execute_meta_tool("search_tools", {"query": "calculate_per_diem", "top_k": 1})
    messages.append({"role": "assistant", "content": None, "tool_calls": [{"id": "s1", "type": "function", "function": {"name": "search_tools", "arguments": '{"query":"calculate_per_diem","top_k":1}'}}]})
    messages.append({"role": "tool", "tool_call_id": "s1", "content": s_out})

    inspector.record_request("with_lazyloader", 2, DEMO_PROMPTS[1], messages, exposed_2_tools, ["call_tool"])
    c_out = middleware.execute_meta_tool("call_tool", {"tool_name": "calculate_per_diem", "arguments": {"city": "London", "country_code": "GB", "trip_days": 4}})
    messages.append({"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "call_tool", "arguments": '{"tool_name":"calculate_per_diem","arguments":{"city":"London","country_code":"GB","trip_days":4}}'}}]})
    messages.append({"role": "tool", "tool_call_id": "c1", "content": c_out})
    inspector.record_request("with_lazyloader", 2, DEMO_PROMPTS[1], messages, exposed_2_tools, ["calculate_per_diem"])
    messages.append({"role": "assistant", "content": f"London per diem: {c_out}"})

    # Turn 3: `search_tools("search flights international travel policy")` -> `call_tool(...)`
    messages.append({"role": "user", "content": DEMO_PROMPTS[2]})
    inspector.record_request("with_lazyloader", 3, DEMO_PROMPTS[2], messages, exposed_2_tools, ["search_tools"])
    s3_out = middleware.execute_meta_tool("search_tools", {"query": "search flights international travel policy", "top_k": 2})
    messages.append({"role": "assistant", "content": None, "tool_calls": [{"id": "s2", "type": "function", "function": {"name": "search_tools", "arguments": '{"query":"search flights international travel policy","top_k":2}'}}]})
    messages.append({"role": "tool", "tool_call_id": "s2", "content": s3_out})

    inspector.record_request("with_lazyloader", 3, DEMO_PROMPTS[2], messages, exposed_2_tools, ["call_tool"])
    f_out = middleware.execute_meta_tool("call_tool", {"tool_name": "search_flights", "arguments": {"origin_airport": "BLR", "destination_airport": "SEA", "departure_date": "2026-12-22"}})
    p_out = middleware.execute_meta_tool("call_tool", {"tool_name": "check_travel_policy", "arguments": {"trip_type": "international", "advance_booking_days": 8, "flight_duration_hours": 16.5}})
    messages.append({"role": "assistant", "content": None, "tool_calls": [
        {"id": "c2", "type": "function", "function": {"name": "call_tool", "arguments": '{"tool_name":"search_flights","arguments":{"origin_airport":"BLR","destination_airport":"SEA","departure_date":"2026-12-22"}}'}},
        {"id": "c3", "type": "function", "function": {"name": "call_tool", "arguments": '{"tool_name":"check_travel_policy","arguments":{"trip_type":"international","advance_booking_days":8,"flight_duration_hours":16.5}}'}},
    ]})
    messages.append({"role": "tool", "tool_call_id": "c2", "content": f_out})
    messages.append({"role": "tool", "tool_call_id": "c3", "content": p_out})
    inspector.record_request("with_lazyloader", 3, DEMO_PROMPTS[2], messages, exposed_2_tools, ["search_flights", "check_travel_policy"])
    messages.append({"role": "assistant", "content": f"Flights: {f_out} | Policy: {p_out}"})

    # Turn 4: Follow-up summary (only 2 tiny meta-tools sent)
    messages.append({"role": "user", "content": DEMO_PROMPTS[3]})
    inspector.record_request("with_lazyloader", 4, DEMO_PROMPTS[3], messages, exposed_2_tools, [])
    messages.append({"role": "assistant", "content": "Summary ready."})

    return inspector


def main() -> None:
    console = Console()
    inspector = run_agent_with_lazyloader(use_live_llm=bool(os.getenv("OPENAI_API_KEY") or os.getenv("AZURE_OPENAI_API_KEY")))

    table = Table(title="Travel Agent WITH LazyLoaderMiddleware", show_lines=True)
    table.add_column("Turn", justify="center", style="bold")
    table.add_column("Prompt", max_width=45)
    table.add_column("Schemas Sent", justify="right", style="green")
    table.add_column("Schema Tokens", justify="right", style="yellow")
    table.add_column("Message Tokens", justify="right")
    table.add_column("Total Input", justify="right", style="bold")

    for r in inspector.reports:
        snippet = (r.user_prompt[:42] + "...") if len(r.user_prompt) > 42 else r.user_prompt
        table.add_row(str(r.turn), snippet, str(r.exposed_tool_count), f"{r.schema_tokens:,}", f"{r.message_tokens:,}", f"{r.total_input_tokens:,}")

    console.print(table)
    console.print(Panel(
        f"[bold green]LazyLoader Active:[/bold green] Only [bold]{inspector.reports[0].exposed_tool_count} static meta-tools "
        f"({inspector.reports[0].schema_tokens:,} tokens)[/bold] are sent per request.\n"
        f"Cumulative Schema Tokens: [bold yellow]{inspector.total_schema_tokens():,}[/bold yellow] | "
        f"Total Input Tokens: [bold]{inspector.total_input_tokens():,}[/bold]",
        border_style="green",
    ))


if __name__ == "__main__":
    main()
