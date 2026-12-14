"""
Travel Agent WITHOUT LazyLoader (Direct MCP Connection).

This script demonstrates the common misconception:
Even when the user's prompt is a greeting (Turn 1) or explicitly names one tool
like `calculate_per_diem` (Turn 2), a standard MCP host still serializes ALL 22
tool schemas into every single LLM request.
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
    "Use the available tools to answer employee travel, policy, and expense questions."
)


def run_agent_without_lazyloader(
    inspector: PayloadInspector | None = None,
    use_live_llm: bool = False,
) -> PayloadInspector:
    """Run the 4-turn travel conversation sending ALL 22 MCP schemas on every request."""
    inspector = inspector or PayloadInspector(model="gpt-4o")

    # Direct MCP connection: every registered tool schema is exposed upfront.
    catalog_helper = LazyLoaderMiddleware.from_mcp_server(mcp)
    all_22_schemas = catalog_helper.get_all_tool_schemas()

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
                inspector.record_request("without_lazyloader", turn, prompt, messages, all_22_schemas, invoked)
                resp = client.chat.completions.create(model=deployment, messages=messages, tools=all_22_schemas, temperature=0)
                msg = resp.choices[0].message
                messages.append(msg.model_dump())
                if not msg.tool_calls:
                    break
                for tc in msg.tool_calls:
                    args = json.loads(tc.function.arguments or "{}")
                    out = catalog_helper.call_tool(tc.function.name, args)
                    invoked.append(tc.function.name)
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
        return inspector

    # Deterministic local run showing the exact outbound wire payloads per turn
    # Turn 1: Greeting (0 tools needed, yet all 22 schemas are sent!)
    messages.append({"role": "user", "content": DEMO_PROMPTS[0]})
    inspector.record_request("without_lazyloader", 1, DEMO_PROMPTS[0], messages, all_22_schemas, [])
    messages.append({"role": "assistant", "content": "I can help with flights, hotels, travel policy, per-diem, and expenses."})

    # Turn 2: Prompt explicitly names `calculate_per_diem` (Myth: only 1 schema sent. Reality: all 22 sent!)
    messages.append({"role": "user", "content": DEMO_PROMPTS[1]})
    inspector.record_request("without_lazyloader", 2, DEMO_PROMPTS[1], messages, all_22_schemas, ["calculate_per_diem"])
    per_diem_out = catalog_helper.call_tool("calculate_per_diem", {"city": "London", "country_code": "GB", "trip_days": 4})
    messages.append({"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "calculate_per_diem", "arguments": '{"city":"London","country_code":"GB","trip_days":4}'}}]})
    messages.append({"role": "tool", "tool_call_id": "c1", "content": per_diem_out})
    inspector.record_request("without_lazyloader", 2, DEMO_PROMPTS[1], messages, all_22_schemas, ["calculate_per_diem"])
    messages.append({"role": "assistant", "content": f"London per diem: {per_diem_out}"})

    # Turn 3: Multi-tool flight search + policy check
    messages.append({"role": "user", "content": DEMO_PROMPTS[2]})
    inspector.record_request("without_lazyloader", 3, DEMO_PROMPTS[2], messages, all_22_schemas, ["search_flights", "check_travel_policy"])
    flights_out = catalog_helper.call_tool("search_flights", {"origin_airport": "BLR", "destination_airport": "SEA", "departure_date": "2026-12-22"})
    policy_out = catalog_helper.call_tool("check_travel_policy", {"trip_type": "international", "advance_booking_days": 8, "flight_duration_hours": 16.5})
    messages.append({"role": "assistant", "content": None, "tool_calls": [
        {"id": "c2", "type": "function", "function": {"name": "search_flights", "arguments": '{"origin_airport":"BLR","destination_airport":"SEA","departure_date":"2026-12-22"}'}},
        {"id": "c3", "type": "function", "function": {"name": "check_travel_policy", "arguments": '{"trip_type":"international","advance_booking_days":8,"flight_duration_hours":16.5}'}},
    ]})
    messages.append({"role": "tool", "tool_call_id": "c2", "content": flights_out})
    messages.append({"role": "tool", "tool_call_id": "c3", "content": policy_out})
    inspector.record_request("without_lazyloader", 3, DEMO_PROMPTS[2], messages, all_22_schemas, ["search_flights", "check_travel_policy"])
    messages.append({"role": "assistant", "content": f"Flights: {flights_out} | Policy: {policy_out}"})

    # Turn 4: Follow-up summary (0 tools needed, yet all 22 schemas are sent again!)
    messages.append({"role": "user", "content": DEMO_PROMPTS[3]})
    inspector.record_request("without_lazyloader", 4, DEMO_PROMPTS[3], messages, all_22_schemas, [])
    messages.append({"role": "assistant", "content": "Summary ready."})

    return inspector


def main() -> None:
    console = Console()
    inspector = run_agent_without_lazyloader(use_live_llm=bool(os.getenv("OPENAI_API_KEY") or os.getenv("AZURE_OPENAI_API_KEY")))

    table = Table(title="Travel Agent WITHOUT LazyLoader (Myth-Buster Proof)", show_lines=True)
    table.add_column("Turn", justify="center", style="bold")
    table.add_column("Prompt", max_width=45)
    table.add_column("Schemas Sent", justify="right", style="red")
    table.add_column("Schema Tokens", justify="right", style="yellow")
    table.add_column("Message Tokens", justify="right")
    table.add_column("Total Input", justify="right", style="bold")

    for r in inspector.reports:
        snippet = (r.user_prompt[:42] + "...") if len(r.user_prompt) > 42 else r.user_prompt
        table.add_row(str(r.turn), snippet, str(r.exposed_tool_count), f"{r.schema_tokens:,}", f"{r.message_tokens:,}", f"{r.total_input_tokens:,}")

    console.print(table)
    console.print(Panel(
        f"[bold red]Myth Busted:[/bold red] Even on Turn 1 (greeting) and Turn 2 (naming `calculate_per_diem` in text),\n"
        f"all [bold]{inspector.reports[0].exposed_tool_count} schemas ({inspector.reports[0].schema_tokens:,} tokens)[/bold] are sent on EVERY request.\n"
        f"Cumulative Schema Tokens: [bold yellow]{inspector.total_schema_tokens():,}[/bold yellow] | "
        f"Total Input Tokens: [bold]{inspector.total_input_tokens():,}[/bold]",
        border_style="red",
    ))


if __name__ == "__main__":
    main()
