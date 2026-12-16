"""
Travel Agent WITHOUT LazyLoader — built with Microsoft Agent Framework (MAF) + MCPStdioTool.

Notice: We do NOT manually pass any tool schemas in this file.
We simply connect MAF's `Agent` to `travel_mcp_server.py` via `MCPStdioTool`.
MAF automatically calls `list_tools()` on the MCP server and injects ALL 22 tool
schemas into every single LLM request—even on Turn 1 (a greeting) and Turn 2
(where `calculate_per_diem` is explicitly named in the prompt).
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from agent_framework import Agent, MCPStdioTool
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from lazyloader import MAFPayloadInspectorMiddleware, PayloadInspector  # noqa: E402
from travel_agent import DEMO_PROMPTS  # noqa: E402
from travel_agent.simulated_chat_client import create_maf_chat_client, has_live_llm_credentials  # noqa: E402

SERVER_SCRIPT = Path(__file__).resolve().parent / "travel_mcp_server.py"

SYSTEM_PROMPT = (
    "You are a Corporate Travel & Expense Concierge. "
    "Use the available tools to answer employee travel, policy, and expense questions."
)


async def run_agent_without_lazyloader_async(
    inspector: PayloadInspector | None = None,
    use_live_llm: bool = False,
) -> PayloadInspector:
    """Run the 4-turn conversation using a real MAF Agent connected directly to the MCP server."""
    inspector = inspector or PayloadInspector(model="gpt-4o")
    inspector_mw = MAFPayloadInspectorMiddleware(agent_name="without_lazyloader", inspector=inspector)
    chat_client = create_maf_chat_client(use_lazyloader=False, use_live_llm=use_live_llm)

    async with MCPStdioTool(
        name="travel_mcp",
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
    ) as mcp_server:
        agent = Agent(
            client=chat_client,
            name="TravelAgentWithoutLazyLoader",
            instructions=SYSTEM_PROMPT,
            tools=[mcp_server],        # <-- Standard MAF + MCP wiring (MAF fetches all 22 tools)
            middleware=[inspector_mw],  # <-- Captures what MAF actually sends to the LLM
        )
        session = agent.create_session()

        for turn, prompt in enumerate(DEMO_PROMPTS, start=1):
            inspector_mw.set_turn(turn, prompt)
            await agent.run(prompt, session=session)

    return inspector


def run_agent_without_lazyloader(
    inspector: PayloadInspector | None = None,
    use_live_llm: bool = False,
) -> PayloadInspector:
    return asyncio.run(run_agent_without_lazyloader_async(inspector=inspector, use_live_llm=use_live_llm))


def main() -> None:
    console = Console()
    use_live = has_live_llm_credentials()
    inspector = run_agent_without_lazyloader(use_live_llm=use_live)

    table = Table(title="MAF Travel Agent WITHOUT LazyLoader (Captured Middleware Logs)", show_lines=True)
    table.add_column("Turn", justify="center", style="bold")
    table.add_column("Step", style="cyan")
    table.add_column("Prompt", max_width=38)
    table.add_column("Tools MAF Sent", justify="right", style="red")
    table.add_column("Schema Tokens", justify="right", style="yellow")
    table.add_column("Message Tokens", justify="right")
    table.add_column("Total Input", justify="right", style="bold")

    for r in inspector.reports:
        if r.request_stage == "user prompt":
            snippet = (r.user_prompt[:35] + "...") if len(r.user_prompt) > 35 else r.user_prompt
        else:
            snippet = "-> returning tool output to LLM"
        table.add_row(str(r.turn), r.request_stage, snippet, str(r.exposed_tool_count), f"{r.schema_tokens:,}", f"{r.message_tokens:,}", f"{r.total_input_tokens:,}")

    console.print(table)
    console.print(Panel(
        f"[bold red]Myth Busted (Captured from MAF ChatMiddleware):[/bold red]\n"
        f"Even though we only passed `tools=[mcp_server]` and Turn 2 named `calculate_per_diem` in the prompt,\n"
        f"MAF automatically sent all [bold]{inspector.reports[0].exposed_tool_count} schemas ({inspector.reports[0].schema_tokens:,} tokens)[/bold] on EVERY LLM request.\n"
        f"Cumulative Schema Tokens: [bold yellow]{inspector.total_schema_tokens():,}[/bold yellow] | "
        f"Total Input Tokens: [bold]{inspector.total_input_tokens():,}[/bold]",
        border_style="red",
    ))


if __name__ == "__main__":
    main()
