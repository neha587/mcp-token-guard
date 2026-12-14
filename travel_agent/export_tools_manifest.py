"""Export all 22 Corporate Travel MCP tool schemas to travel_agent/tools_manifest.json for CI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from lazyloader import LazyLoaderMiddleware  # noqa: E402
from travel_agent.travel_mcp_server import mcp  # noqa: E402


def export_manifest(output_path: Path) -> List[Dict[str, Any]]:
    middleware = LazyLoaderMiddleware.from_mcp_server(mcp)
    schemas = middleware.get_all_tool_schemas()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(schemas, indent=2) + "\n", encoding="utf-8")
    return schemas


def main() -> None:
    parser = argparse.ArgumentParser(description="Export travel MCP server tool schemas to JSON.")
    parser.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent / "tools_manifest.json"),
        help="Output JSON path (default: travel_agent/tools_manifest.json)",
    )
    args = parser.parse_args()
    out_path = Path(args.out)
    schemas = export_manifest(out_path)
    print(f"Exported {len(schemas)} tool schemas to {out_path}")


if __name__ == "__main__":
    main()
