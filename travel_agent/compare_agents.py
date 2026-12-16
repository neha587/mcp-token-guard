"""Side-by-side comparison: CI Audit + Travel Agent WITHOUT vs. WITH LazyLoaderMiddleware."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from lazyloader import PayloadInspector, TokenAuditor  # noqa: E402
from travel_agent.agent_with_lazyloader import run_agent_with_lazyloader  # noqa: E402
from travel_agent.agent_without_lazyloader import run_agent_without_lazyloader  # noqa: E402
from travel_agent.export_tools_manifest import export_manifest  # noqa: E402
from travel_agent.simulated_chat_client import has_live_llm_credentials  # noqa: E402


def run_comparison(use_live_llm: bool = False, budget: int = 2000, input_cost_per_1m: float = 2.50) -> Dict[str, Any]:
    manifest_path = Path(__file__).resolve().parent / "tools_manifest.json"
    schemas = export_manifest(manifest_path)

    auditor = TokenAuditor(budget_limit=budget, model="gpt-4o", input_cost_per_1m=input_cost_per_1m)
    audit_report = auditor.audit_schemas(schemas, avg_turns=4)

    inspector = PayloadInspector(model="gpt-4o")
    run_agent_without_lazyloader(inspector=inspector, use_live_llm=use_live_llm)
    run_agent_with_lazyloader(inspector=inspector, use_live_llm=use_live_llm)

    base_schema = inspector.total_schema_tokens("without_lazyloader")
    lazy_schema = inspector.total_schema_tokens("with_lazyloader")
    base_total = inspector.total_input_tokens("without_lazyloader")
    lazy_total = inspector.total_input_tokens("with_lazyloader")

    schema_pct_saved = round((1 - lazy_schema / base_schema) * 100, 1) if base_schema else 0.0
    total_pct_saved = round((1 - lazy_total / base_total) * 100, 1) if base_total else 0.0
    cost_base_10k = round(((base_total / 1_000_000) * input_cost_per_1m) * 10_000, 2)
    cost_lazy_10k = round(((lazy_total / 1_000_000) * input_cost_per_1m) * 10_000, 2)

    return {
        "tool_count": len(schemas),
        "audit_report": audit_report,
        "inspector": inspector,
        "without_schema_tokens": base_schema,
        "with_schema_tokens": lazy_schema,
        "without_total_tokens": base_total,
        "with_total_tokens": lazy_total,
        "schema_pct_saved": schema_pct_saved,
        "total_pct_saved": total_pct_saved,
        "cost_base_10k": cost_base_10k,
        "cost_lazy_10k": cost_lazy_10k,
        "cost_saved_10k": round(cost_base_10k - cost_lazy_10k, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare Travel Agent WITHOUT vs. WITH LazyLoaderMiddleware.")
    parser.add_argument("--live", action="store_true", help="Use live OpenAI / Azure OpenAI credentials")
    parser.add_argument("--budget", type=int, default=2000, help="CI token budget limit")
    args = parser.parse_args()

    use_live = args.live or has_live_llm_credentials()
    res = run_comparison(use_live_llm=use_live, budget=args.budget)
    rep = res["audit_report"]

    console = Console()
    console.print(Panel.fit(
        f"[bold white]Step 1: Shift-Left CI Gate (travel_agent/tools_manifest.json)[/bold white]\n"
        f"Catalog: [cyan]{res['tool_count']} Corporate Travel & Expense tools[/cyan]\n"
        f"Upfront Schema Tokens: [bold red]{rep.total_schema_tokens:,}[/bold red] | Budget: [bold]{rep.budget_limit:,}[/bold] | Verdict: [bold red]{rep.status}[/bold red]",
        border_style="red",
    ))

    table = Table(title="Step 2: 4-Turn Comparison (Without vs. With LazyLoaderMiddleware)", show_lines=True)
    table.add_column("Metric", style="bold")
    table.add_column("Without LazyLoader (22 tools)", justify="right", style="red")
    table.add_column("With LazyLoader (2 meta-tools)", justify="right", style="green")
    table.add_column("Savings", justify="right", style="bold cyan")

    table.add_row("Cumulative Tool-Schema Tokens", f"{res['without_schema_tokens']:,}", f"{res['with_schema_tokens']:,}", f"-{res['schema_pct_saved']}%")
    table.add_row("Total Input Tokens (Messages + Tools)", f"{res['without_total_tokens']:,}", f"{res['with_total_tokens']:,}", f"-{res['total_pct_saved']}%")
    table.add_row("Input Cost / 10,000 Sessions (GPT-4o)", f"${res['cost_base_10k']:,.2f}", f"${res['cost_lazy_10k']:,.2f}", f"Saves ${res['cost_saved_10k']:,.2f}")
    console.print(table)


if __name__ == "__main__":
    main()
