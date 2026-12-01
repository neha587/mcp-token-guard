import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_token_guard import (  # noqa: E402
    MCPTokenAuditor,
    compare_audit_reports,
    format_audit_markdown,
    load_schemas_from_paths,
)


SAMPLE_TOOLS_MCP = {
    "tools": [
        {
            "name": "get_order_status",
            "description": "Fetch order status by ID.",
            "inputSchema": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
        },
        {
            "name": "heavy_search_tool",
            "description": " ".join(["verbose"] * 60),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "region": {"type": "string", "enum": [f"r{i}" for i in range(12)]},
                    "p1": {"type": "string"},
                    "p2": {"type": "string"},
                    "p3": {"type": "string"},
                    "p4": {"type": "string"},
                    "p5": {"type": "string"},
                    "p6": {"type": "string"},
                },
            },
        },
    ]
}


class TestMCPTokenGuard(unittest.TestCase):
    def test_load_schemas_supports_mcp_tools_wrapper_and_globs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "a.tools.json"
            p2 = Path(tmp) / "b.tools.json"
            p1.write_text(json.dumps(SAMPLE_TOOLS_MCP), encoding="utf-8")
            p2.write_text(
                json.dumps([{"type": "function", "function": {"name": "ping", "description": "Ping", "parameters": {"type": "object", "properties": {}}}}]),
                encoding="utf-8",
            )
            schemas, files = load_schemas_from_paths([f"{tmp}/*.tools.json"])
            self.assertEqual(len(files), 2)
            self.assertEqual(len(schemas), 3)
            self.assertEqual(schemas[0]["function"]["name"], "get_order_status")
            self.assertEqual(schemas[2]["function"]["name"], "ping")

            schemas_multi, files_multi = load_schemas_from_paths([f"{p1} {p2}"])
            self.assertEqual(len(files_multi), 2)
            self.assertEqual(len(schemas_multi), 3)

    def test_audit_statuses_and_bloat_hints(self):
        schemas = [
            {"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}}
            for t in SAMPLE_TOOLS_MCP["tools"]
        ]
        pass_report = MCPTokenAuditor(budget_limit=5000).audit_schemas(schemas)
        self.assertEqual(pass_report.status, "PASS")

        fail_report = MCPTokenAuditor(budget_limit=50).audit_schemas(schemas)
        self.assertEqual(fail_report.status, "FAIL")
        self.assertGreater(fail_report.est_excess_cost_10k_runs, 0)
        heaviest = fail_report.top_heaviest_tools[0]
        self.assertEqual(heaviest["name"], "heavy_search_tool")
        self.assertIn("long description", heaviest["hint"])
        self.assertIn("7 parameters", heaviest["hint"])
        self.assertIn("large enum", heaviest["hint"])

    def test_compare_and_markdown_output(self):
        auditor = MCPTokenAuditor(budget_limit=100)
        base_schemas = [{"type": "function", "function": {"name": "t1", "description": "Short", "parameters": {"type": "object", "properties": {}}}}]
        curr_schemas = base_schemas + [
            {"type": "function", "function": {"name": "t2", "description": "Another tool with a longer description", "parameters": {"type": "object", "properties": {}}}}
        ]
        base_rep = auditor.audit_schemas(base_schemas)
        curr_rep = auditor.audit_schemas(curr_schemas)
        diff = compare_audit_reports(curr_rep, base_rep)
        self.assertGreater(diff["token_delta"], 0)
        self.assertEqual(diff["tool_count_delta"], 1)

        md = format_audit_markdown(curr_rep, "tools.json", {"team": "core", "environment": "ci"}, comparison=diff)
        self.assertIn("MCP Token Guard Audit", md)
        self.assertIn("Baseline Diff", md)
        self.assertIn("Top 5 Heaviest Tool Schemas", md)

    def test_cli_audit_outputs_and_fail_on_breach(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools_path = Path(tmp) / "tools.json"
            md_path = Path(tmp) / "report.md"
            json_path = Path(tmp) / "report.json"
            summary_path = Path(tmp) / "gh_summary.md"
            tools_path.write_text(json.dumps(SAMPLE_TOOLS_MCP), encoding="utf-8")

            env = os.environ.copy()
            env["GITHUB_STEP_SUMMARY"] = str(summary_path)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "cli.py"),
                    "audit",
                    "--tools",
                    str(tools_path),
                    "--budget",
                    "50",
                    "--fail-on-breach",
                    "--markdown-out",
                    str(md_path),
                    "--json-out",
                    str(json_path),
                    "--github-step-summary",
                    "--telemetry-out",
                    str(Path(tmp) / "tel.jsonl"),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(md_path.exists())
            self.assertTrue(json_path.exists())
            self.assertTrue(summary_path.exists())
            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "FAIL")
            self.assertEqual(data["tool_count"], 2)


if __name__ == "__main__":
    unittest.main()
