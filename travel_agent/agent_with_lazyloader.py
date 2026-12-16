"""
Travel Agent WITH LazyLoaderMiddleware — built with Microsoft Agent Framework (MAF).

Shows the 3-step integration:
  1. Wrap the MCP server:      lazyloader = LazyLoaderMiddleware.from_mcp_server(mcp)
  2. Expose only 2 meta-tools: tools=lazyloader.as_maf_tools()
  3. MAF runs the exact same 4-turn conversation with only 2 schemas exposed!
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from agent_framework import Agent
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from lazyloader import LazyLoaderMiddleware, MAFPayloadInspectorMiddleware, PayloadInspector  # noqa: E402
from travel_agent import DEMO_PROMPTS  # noqa: E402
from travel_agent.simulated_chat_client import create_maf_chat_client, has_live_llm_credentials  # noqa: E402
from travel_agent.travel_mcp_server import mcp  # noqa: E402

SYSTEM_PROMPT = (
    "You are a Corporate Travel & Expense Concierge. "
    "Your tools are behind LazyLoaderMiddleware to prevent token bloat. "
    "First call `search_tools` to discover the needed tool schema, then call `call_tool`."
)


async def run_agent_with_lazyloader_async(
    inspector: PayloadInspector | None = None,
    use_live_llm: bool = False,
) -> PayloadInspector:
    """Run the 4-turn conversation using a real MAF Agent wired to LazyLoaderMiddleware."""
    inspector = inspector or PayloadInspector(model="gpt-4o")
    inspector_mw = MAFPayloadInspectorMiddleware(agent_name="with_lazyloader", inspector=inspector)
    chat_client = create_maf_chat_client(use_lazyloader=True, use_live_llm=use_live_llm)

    # -----------------------------------------------------------------------
    # LAZYLOADER INTEGRATION (only search_tools + call_tool exposed to MAF)
    # -----------------------------------------------------------------------
    lazyloader = await LazyLoaderMiddleware.afrom_mcp_server(mcp)

    agent = Agent(
        client=chat_client,
        name="TravelAgentWithLazyLoader",
        instructions=SYSTEM_PROMPT,
        tools=lazyloader.as_maf_tools(),  # <-- Only 2 static meta-tools instead of 22!
        middleware=[inspector_mw],
    )
    session = agent.create_session()

    for turn, prompt in enumerate(DEMO_PROMPTS, start=1):
        inspector_mw.set_turn(turn, prompt)
        await agent.run(prompt, session=session)

    return inspector


def run_agent_with_lazyloader(
    inspector: PayloadInspector | None = None,
    use_live_llm: bool = False,
) -> PayloadInspector:
    return asyncio.run(run_agent_with_lazyloader_async(inspector=inspector, use_live_llm=use_live_llm))


def main() -> None:
    console = Console()
    use_live = has_live_llm_credentials()
    inspector = run_agent_with_lazyloader(use_live_llm=use_live)

    table = Table(title="MAF Travel Agent WITH LazyLoaderMiddleware (Captured Middleware Logs)", show_lines=True)
    table.add_column("Turn", justify="center", style="bold")
    table.add_column("Step", style="cyan")
    table.add_column("Prompt", max_width=38)
    table.add_column("Tools MAF Sent", justify="right", style="green")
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
        f"[bold green]LazyLoader Active (Captured from MAF ChatMiddleware):[/bold green]\n"
        f"MAF sent only [bold]{inspector.reports[0].exposed_tool_count} static meta-tools "
        f"({inspector.reports[0].schema_tokens:,} tokens)[/bold] per LLM request.\n"
        f"Cumulative Schema Tokens: [bold yellow]{inspector.total_schema_tokens():,}[/bold yellow] | "
        f"Total Input Tokens: [bold]{inspector.total_input_tokens():,}[/bold]",
        border_style="green",
    ))


if __name__ == "__main__":
    main()
