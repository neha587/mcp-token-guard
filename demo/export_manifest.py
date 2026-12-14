"""Export tool schemas from the Corporate Travel & Expense MCP server to JSON for CI auditing."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from demo.travel_mcp_server import mcp  # noqa: E402
from mcp_token_guard import LazyMCPProxy  # noqa: E402


def export_travel_manifest(output_path: Path) -> List[Dict[str, Any]]:
    proxy = LazyMCPProxy.from_fastmcp(mcp)
    schemas = proxy.get_all_full_schemas()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(schemas, indent=2) + "\n", encoding="utf-8")
    return schemas


def main() -> None:
    parser = argparse.ArgumentParser(description="Export travel MCP server tool schemas to JSON.")
    parser.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent / "tools_manifest.json"),
        help="Output JSON path (default: demo/tools_manifest.json)",
    )
    args = parser.parse_args()
    out_path = Path(args.out)
    schemas = export_travel_manifest(out_path)
    print(f"Exported {len(schemas)} tool schemas to {out_path}")


if __name__ == "__main__":
    main()
