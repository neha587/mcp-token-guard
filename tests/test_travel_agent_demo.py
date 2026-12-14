import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from lazyloader import LazyLoaderMiddleware  # noqa: E402
from travel_agent.compare_agents import run_comparison  # noqa: E402
from travel_agent.travel_mcp_server import mcp  # noqa: E402


class TestTravelAgentDemo(unittest.TestCase):
    def test_lazyloader_exposes_only_two_tools_and_executes_per_diem(self):
        middleware = LazyLoaderMiddleware.from_mcp_server(mcp)
        self.assertEqual(len(middleware.catalog), 22)
        exposed = middleware.get_exposed_schemas()
        self.assertEqual([s["function"]["name"] for s in exposed], ["search_tools", "call_tool"])

        search_res = middleware.execute_meta_tool("search_tools", {"query": "calculate_per_diem", "top_k": 1})
        self.assertIn("calculate_per_diem", search_res)

        call_res = middleware.execute_meta_tool(
            "call_tool",
            {"tool_name": "calculate_per_diem", "arguments": {"city": "London", "country_code": "GB", "trip_days": 4}},
        )
        self.assertIn("402.5", call_res)

    def test_without_vs_with_lazyloader_myth_buster(self):
        res = run_comparison(use_live_llm=False, budget=2000)
        self.assertEqual(res["tool_count"], 22)
        self.assertEqual(res["audit_report"].status, "FAIL")
        self.assertGreater(res["schema_pct_saved"], 85.0)
        self.assertGreater(res["total_pct_saved"], 45.0)

        without_reports = [r for r in res["inspector"].reports if r.agent_name == "without_lazyloader"]
        with_reports = [r for r in res["inspector"].reports if r.agent_name == "with_lazyloader"]
        self.assertTrue(all(r.exposed_tool_count == 22 for r in without_reports))
        self.assertTrue(all(r.exposed_tool_count == 2 for r in with_reports))


if __name__ == "__main__":
    unittest.main()
