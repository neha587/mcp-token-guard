import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from demo.lazy_loader_proxy import LazyLoadingMCPProxy  # noqa: E402
from demo.run_demo import run_benchmark  # noqa: E402
from demo.travel_mcp_server import mcp  # noqa: E402


class TestCorporateTravelDemo(unittest.TestCase):
    def test_proxy_exposes_only_two_tools_and_discovers_per_diem(self):
        proxy = LazyLoadingMCPProxy.from_fastmcp(mcp)
        self.assertEqual(len(proxy.catalog), 22)
        static_schemas = proxy.get_proxy_schemas()
        self.assertEqual([s["function"]["name"] for s in static_schemas], ["search_tools", "call_tool"])

        search_res = proxy.execute_proxy_tool("search_tools", {"query": "calculate_per_diem", "top_k": 1})
        self.assertIn("calculate_per_diem", search_res)
        call_res = proxy.execute_proxy_tool(
            "call_tool",
            {"tool_name": "calculate_per_diem", "arguments": {"city": "London", "country_code": "GB", "trip_days": 4}},
        )
        self.assertIn("402.5", call_res)

    def test_benchmark_proves_baseline_vs_proxy_savings(self):
        res = run_benchmark(mode="local", budget=2000)
        self.assertEqual(res["tool_count"], 22)
        self.assertEqual(res["audit_report"].status, "FAIL")
        self.assertGreater(res["schema_pct_saved"], 85.0)
        self.assertGreater(res["total_pct_saved"], 45.0)

        baseline_snaps = [s for s in res["snapshots"] if s.mode == "baseline"]
        proxy_snaps = [s for s in res["snapshots"] if s.mode == "proxy"]
        self.assertTrue(all(s.exposed_tool_count == 22 for s in baseline_snaps))
        self.assertTrue(all(s.exposed_tool_count == 2 for s in proxy_snaps))


if __name__ == "__main__":
    unittest.main()
