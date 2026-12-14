# MCP Token Guard & LazyLoader

A practical toolkit to **debunk, audit, and eliminate MCP tool-schema token bloat**.

---

## The Myth We Are Breaking

Many teams assume: *"If I write the tool's name in my prompt (e.g., `Use calculate_per_diem`), the LLM only loads that one tool's schema."*

**That is false.** Standard MCP hosts serialize **every connected tool's full JSON schema** into every LLM request—even on a simple greeting or when a single tool is named in the prompt.

---

## Repository Structure

```text
mcp-token-guard/
├── .github/workflows/
│   └── token-guard.yml              # CI workflow (runs tests & self-tests the GitHub Action)
├── action.yml                       # Reusable GitHub Action (must live at repo root)
├── policy.json                      # Default token budget & pricing config
├── pyproject.toml                   # Python package (`lazyloader`) + CLI (`mcp-token-guard`)
│
├── src/lazyloader/                  # Reusable Python package
│   ├── middleware.py                # LazyLoaderMiddleware (exposes only search_tools + call_tool)
│   ├── token_auditor.py             # TokenAuditor + tiktoken measurement + Markdown reports
│   ├── payload_inspector.py         # Measures prompt tokens vs. tool-schema tokens per request
│   └── cli.py                       # `mcp-token-guard` CLI used by action.yml
│
├── travel_agent/                    # Realistic 22-tool Corporate Travel & Expense demo
│   ├── travel_mcp_server.py         # 22-tool MCP server (Flights, Hotels, Policy & Expenses)
│   ├── export_tools_manifest.py     # Exports tools_manifest.json for the CI gate
│   ├── tools_manifest.json          # Exported 22-tool schema catalog
│   ├── agent_without_lazyloader.py  # Direct MCP agent (proves all 22 schemas are sent!)
│   ├── agent_with_lazyloader.py     # Same agent integrated with LazyLoaderMiddleware (2 tools!)
│   └── compare_agents.py            # Side-by-side comparison & cost savings
│
└── tests/
    ├── test_token_auditor.py        # CI auditor & CLI tests
    └── test_travel_agent_demo.py    # LazyLoaderMiddleware & Travel Agent demo tests
```

---

## 1. Run the Travel Agent Demo (Myth-Buster + LazyLoader)

1. **Export schemas & run the CI budget check:**
   ```powershell
   python travel_agent/export_tools_manifest.py
   python -m pip install -e .
   mcp-token-guard audit --tools travel_agent/tools_manifest.json --budget 2000 --fail-on-breach
   ```

2. **See the agent WITHOUT LazyLoader (proves all 22 schemas are sent even on a greeting or named tool):**
   ```powershell
   python travel_agent/agent_without_lazyloader.py
   ```

3. **See the agent WITH LazyLoader (only 2 static meta-tools sent):**
   ```powershell
   python travel_agent/agent_with_lazyloader.py
   ```

4. **Run the side-by-side comparison:**
   ```powershell
   python travel_agent/compare_agents.py
   ```

---

## 2. Use the Reusable GitHub Action in Other Repositories

Other teams can drop this into `.github/workflows/token-guard.yml` in their own repo:

```yaml
name: MCP Token Guard
on:
  pull_request:

permissions:
  contents: read
  pull-requests: write

jobs:
  token-audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - uses: neha587/mcp-token-guard@main
        with:
          tools: '**/*tools*.json'
          budget: '2000'
          base-ref: 'origin/${{ github.base_ref }}'
          fail-on-breach: 'true'
          comment-on-pr: 'true'
```
