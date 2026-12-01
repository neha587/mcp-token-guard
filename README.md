# MCP Token Guard & Dynamic Lazy Loader

A drop-in toolkit to **measure, cap, and reduce MCP tool-schema token bloat**—built for immediate engineering adoption and FinOps governance.

## What You Can Run Right Now

1. **Pre-Flight / CI Schema Token Audit (Immediate Enforcement Lever):**
   Scan *any* team's exported MCP or OpenAI tool JSON file and block bloated catalogs before deployment:
   ```bash
   python cli.py audit --tools sample_enterprise_tools.json --budget 2000 --fail-on-breach
   ```

2. **Side-by-Side Lazy-Loading Benchmark + RBAC + LRU Cap Proof:**
   ```bash
   python cli.py demo --tools sample_enterprise_tools.json --cap 4 --role app_dev
   ```

## Using the GitHub Action in Other Repositories

Other teams can drop this into any repository to measure MCP/OpenAI tool-schema tokens, see PR token deltas, post PR comments, and block budget breaches:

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

### Supported Tool Schema Formats
- OpenAI function tool arrays (`[{"type": "function", "function": {...}}]`)
- MCP `tools/list` JSON payloads (`{"tools": [{"name": ..., "description": ..., "inputSchema": ...}]}` or raw arrays)

## When to Use Built-In Tool Search vs. This Proxy
- **Use Built-In Platform Tool Search (`defer_loading` / Foundry / Responses API):** When you use a supported model/API in a single-stack setup and only need basic deferred schema lookup.
- **Use This Proxy / Gateway Pattern:** When you need **cross-model portability**, **pre-discovery RBAC filtering**, **strict LRU active-tool caps** in long multi-turn sessions, or **CI/gateway token-budget enforcement** across multiple MCP servers.
