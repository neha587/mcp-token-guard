# Corporate Travel & Expense Concierge Demo

This demo proves why **both** Shift-Left CI Auditing and Runtime Lazy-Loading Middleware are needed to control MCP tool-schema token bloat.

## What It Demonstrates

1. **Realistic 22-Tool Enterprise MCP Server ([travel_mcp_server.py](./travel_mcp_server.py)):**
   Covers Flights & Rail (7 tools), Hotels & Ground Transport (6 tools), and Policy, Per-Diem & Expenses (9 tools).
2. **Debunks the "Tool Name in Prompt" Myth:**
   Turn 2 explicitly asks: *"Use `calculate_per_diem` to check the meal allowance for 4 days in London, UK."*
   The wire payload inspector ([payload_inspector.py](./payload_inspector.py)) proves that **Baseline Mode still serializes all 22 full JSON schemas** into the LLM request on Turn 1 (greeting) and Turn 2.
3. **Shift-Left CI Gate:**
   [export_manifest.py](./export_manifest.py) exports the 22 schemas to `demo/tools_manifest.json` so `cli.py audit` and the GitHub Action catch the budget breach before merge.
4. **Runtime Lazy-Loader Middleware ([lazy_loader_proxy.py](./lazy_loader_proxy.py)):**
   Exposes only **2 static meta-tools** (`search_tools` + `call_tool`) to the LLM and loads individual schemas on demand.

## Presenter Runbook

### Step 1: Export & Run the Shift-Left CI Gate
```powershell
python demo/export_manifest.py
python cli.py audit --tools demo/tools_manifest.json --budget 2000 --fail-on-breach
```

### Step 2: Run the 4-Turn Side-by-Side Comparison
```powershell
python demo/run_demo.py
```

*(Optional: Set `OPENAI_API_KEY` or `AZURE_OPENAI_API_KEY` + `AZURE_OPENAI_ENDPOINT` and pass `--mode live` to run against a live LLM endpoint.)*
