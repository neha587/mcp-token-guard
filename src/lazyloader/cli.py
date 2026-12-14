"""CLI entry point for `mcp-token-guard` (used by GitHub Action and local CI audits)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from lazyloader.token_auditor import (
    TokenAuditor,
    compare_audit_reports,
    format_audit_markdown,
    load_policy,
    load_schemas_from_json_data,
    load_schemas_from_paths,
)

console = Console()


def _load_baseline_from_git(base_ref: str, tool_files: list[str]) -> list[dict]:
    baseline_schemas: list[dict] = []
    for path in tool_files:
        git_path = path.replace("\\", "/")
        proc = subprocess.run(
            ["git", "show", f"{base_ref}:{git_path}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            raw = json.loads(proc.stdout)
            baseline_schemas.extend(load_schemas_from_json_data(raw))
    return baseline_schemas


def cmd_audit(args: argparse.Namespace) -> None:
    policy = load_policy(args.policy)
    budget = args.budget if args.budget is not None else int(policy.get("token_budget_limit", 2000))
    turns = args.turns if args.turns is not None else int(policy.get("avg_turns_for_cost_est", 3))
    model = args.model or policy.get("pricing", {}).get("model", "gpt-4o")
    in_cost = float(policy.get("pricing", {}).get("input_cost_per_1m", 2.50))

    tool_inputs = args.tools if isinstance(args.tools, list) else [args.tools]
    schemas, loaded_files = load_schemas_from_paths(tool_inputs)
    catalog_label = loaded_files[0] if len(loaded_files) == 1 else f"{len(loaded_files)} files"

    auditor = TokenAuditor(budget_limit=budget, model=model, input_cost_per_1m=in_cost)
    report = auditor.audit_schemas(schemas, avg_turns=turns)

    comparison = None
    if args.baseline:
        baseline_schemas, _ = load_schemas_from_paths([args.baseline])
        baseline_report = auditor.audit_schemas(baseline_schemas, avg_turns=turns)
        comparison = compare_audit_reports(report, baseline_report)
    elif args.base_ref:
        baseline_schemas = _load_baseline_from_git(args.base_ref, loaded_files)
        if baseline_schemas:
            baseline_report = auditor.audit_schemas(baseline_schemas, avg_turns=turns)
            comparison = compare_audit_reports(report, baseline_report)

    badge_color = {"PASS": "green", "WARN": "yellow", "FAIL": "red"}[report.status]
    diff_line = ""
    if comparison is not None:
        sign = "+" if comparison["token_delta"] > 0 else ""
        pct_sign = "+" if comparison["pct_delta"] > 0 else ""
        diff_line = f"\nBaseline Diff: [bold]{sign}{comparison['token_delta']:,} tokens ({pct_sign}{comparison['pct_delta']}%)[/bold]"

    console.print(Panel.fit(
        f"[bold]MCP Token Guard Audit[/bold] ([cyan]{policy.get('team')}/{policy.get('environment')}[/cyan])\n"
        f"Catalog: [cyan]{catalog_label}[/cyan] ({report.tool_count} tools)\n"
        f"Total Upfront Schema Tokens: [bold]{report.total_schema_tokens:,}[/bold] | Budget Limit: [bold]{report.budget_limit:,}[/bold]\n"
        f"Policy Verdict: [{badge_color}][bold]{report.status}[/bold][/{badge_color}] | Est. Excess Spend (10k runs x {turns} turns): [bold red]${report.est_excess_cost_10k_runs:,.2f}[/bold red]"
        f"{diff_line}",
        border_style=badge_color,
    ))

    table = Table(title="Top 5 Heaviest Tool Schemas", show_lines=True)
    table.add_column("Tool Name", style="bold")
    table.add_column("Schema Tokens", justify="right", style="yellow")
    table.add_column("Bloat Hint", style="dim")
    for item in report.top_heaviest_tools:
        table.add_row(item["name"], f"{item['tokens']:,}", item.get("hint", "OK"))
    console.print(table)

    md_report = format_audit_markdown(
        report=report,
        catalog_label=catalog_label,
        policy=policy,
        avg_turns=turns,
        comparison=comparison,
    )
    if args.markdown_out:
        out_dir = os.path.dirname(args.markdown_out)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.markdown_out, "w", encoding="utf-8") as f:
            f.write(md_report)

    if args.json_out:
        out_dir = os.path.dirname(args.json_out)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        payload = asdict(report)
        if comparison is not None:
            payload["comparison"] = comparison
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

    if args.github_step_summary:
        summary_path = os.getenv("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as f:
                f.write(md_report + "\n")
        gh_output = os.getenv("GITHUB_OUTPUT")
        if gh_output:
            with open(gh_output, "a", encoding="utf-8") as f:
                f.write(f"status={report.status}\n")
                f.write(f"total-tokens={report.total_schema_tokens}\n")
                f.write(f"tool-count={report.tool_count}\n")
                f.write(f"excess-cost={report.est_excess_cost_10k_runs}\n")

    if args.fail_on_breach and report.status == "FAIL":
        console.print("[bold red]CI/CD Gate Blocked:[/bold red] Tool schema tokens exceed budget. Trim schemas or wrap with LazyLoaderMiddleware.")
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(prog="mcp-token-guard", description="Audit MCP tool schemas for token bloat.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="Audit tool schema token budget against policy/CI gate.")
    p_audit.add_argument("--tools", nargs="+", default=["travel_agent/tools_manifest.json"], help="Path(s) or glob(s) to JSON tool schemas")
    p_audit.add_argument("--policy", default="policy.json", help="Path to policy JSON config")
    p_audit.add_argument("--budget", type=int, default=None, help="Override budget token limit")
    p_audit.add_argument("--turns", type=int, default=None, help="Override average turns per run")
    p_audit.add_argument("--model", default=None, help="Override tokenizer model")
    p_audit.add_argument("--baseline", default=None, help="Path to baseline JSON tool schemas for PR diff")
    p_audit.add_argument("--base-ref", default=None, help="Git ref (e.g., origin/main) to compare baseline schemas against")
    p_audit.add_argument("--markdown-out", default=None, help="Write Markdown audit report to file")
    p_audit.add_argument("--json-out", default=None, help="Write JSON audit report to file")
    p_audit.add_argument("--github-step-summary", action="store_true", help="Write report to $GITHUB_STEP_SUMMARY and outputs to $GITHUB_OUTPUT")
    p_audit.add_argument("--fail-on-breach", action="store_true", help="Exit 1 if status is FAIL")
    p_audit.set_defaults(func=cmd_audit)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
