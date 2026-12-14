# `mcp-token-guard`: End-to-End Architecture & Demo Plan

**Alignment:** Tokenomics Initiative — **Workstream 2: Evaluation-Driven Optimization Utility (Lever 02: Tool-Context Compression)**  
**Goal:** Demonstrate a complete, measurable lifecycle for governing Model Context Protocol (MCP) tool-schema token overhead—from **Shift-Left CI Auditing** to **Runtime Lazy-Loading Middleware**—using a realistic **Corporate Travel & Expense Concierge Agent**.

---

## 1. Executive Narrative (The Story for Peers & Leadership)

### The Core Problem
When an agent connects to one or more enterprise MCP servers, standard MCP hosts serialize **every registered tool's name, description, and full JSON parameter schema** into the model's request payload on **every turn**—even when:
* The user sends a conversational message requiring **zero tools** (e.g., *"Hi, what can you help me with?"*).
* The user explicitly writes a single tool's name inside the text prompt (e.g., *"Use `calculate_per_diem` for London"*).
* Only 1–2 tools out of 20+ are needed to complete a task.

### Why Both Static CI and Runtime Middleware Are Required
1. **Shift-Left CI Gate (Existing `mcp-token-guard`):** Catches bloated tool descriptions, oversized enums, and budget violations *before* code merges into main.
2. **Runtime Lazy-Loader Middleware (New Demo Component):** Even when every individual tool is well-written, connecting 20–50+ enterprise tools creates an unavoidable upfront token tax. The Lazy-Loader Proxy collapses the top-level tool surface down to **two lightweight meta-tools** (`search_tools` and `call_tool`) and loads individual schemas on demand.

---

## 2. End-to-End Architecture Design

### High-Level System Architecture

```text
+-----------------------------------------------------------------------------------+
|                        1. SHIFT-LEFT CI GOVERNANCE (Pre-Merge)                    |
|                                                                                   |
|   [travel_mcp_server.py] ---> Export tools.json ---> [mcp-token-guard CLI / GHA]  |
|                                                         |-- Per-tool token budget |
|                                                         |-- Total catalog budget  |
|                                                         +-- Pass/Fail PR Gate     |
+-----------------------------------------------------------------------------------+

+-----------------------------------------------------------------------------------+
|                     2. RUNTIME COMPARISON (Live Agent Execution)                  |
|                                                                                   |
|  User Prompt ---> [Agent Orchestrator + Payload Inspector (tiktoken)]             |
|                         |                                                         |
|         +---------------+---------------+                                         |
|         |                               |                                         |
|         v (Mode A: Baseline)            v (Mode B: Token-Guard Proxy)             |
|  [Direct MCP Client]             [LazyLoadingMCPProxy]                            |
|  - Injects ALL 22 full           - Exposes ONLY 2 static meta-tools:              |
|    JSON schemas on every turn      1. search_tools(query, top_k)                  |
|  - High upfront token tax          2. call_tool(tool_name, arguments)             |
|         |                               |                                         |
|         +---------------+---------------+                                         |
|                         |                                                         |
|                         v                                                         |
|          [Corporate Travel & Expense MCP Server (22 Tools)]                       |
|           ├── Flights & Rail (7 tools)                                            |
|           ├── Hotels & Ground Transport (6 tools)                                 |
|           └── Policy, Per-Diem & Expenses (9 tools)                               |
+-----------------------------------------------------------------------------------+
```

### Key Architectural Decisions

1. **Static Outer Tool Surface for Prompt-Cache Stability:**
   * Rather than dynamically mutating the top-level `tools` array mid-conversation (which can invalidate prefix prompt caches on LLM endpoints), `LazyLoadingMCPProxy` keeps the outer `tools` array **100% static** (`search_tools` and `call_tool`).
   * Discovered tool schemas are returned inside tool-call responses only when searched or invoked.
2. **Zero-LLM Deterministic Tool Discovery:**
   * `search_tools(query, top_k)` uses lightweight lexical/token-overlap scoring across tool names, domains, descriptions, and parameter keys—adding zero extra LLM calls and sub-millisecond latency.
3. **Wire-Level Payload Inspection (`payload_inspector.py`):**
   * Intercepts the exact outbound LLM request payload (`messages` + `tools`) and uses `tiktoken` (`cl100k_base` / `o200k_base`) to measure **Prompt Text Tokens** separately from **Tool-Schema Tokens**.
   * Directly proves that naming a tool in the prompt text does *not* prevent all 22 schemas from being serialized in Baseline Mode.

---

## 3. Realistic Enterprise Use Case: Corporate Travel & Expense Concierge

The MCP server exposes **22 realistic, non-trivial tools** with structured JSON schemas, validation constraints, enums, and enterprise policy metadata:

| Domain | Tool Name | Purpose |
| :--- | :--- | :--- |
| **Flights & Rail** | `search_flights` | Search corporate-compliant flights by origin, destination, date, and cabin class |
| | `get_flight_details` | Retrieve fare rules, layovers, aircraft type, and CO2 estimate |
| | `hold_flight_booking` | Place a 24-hour corporate courtesy hold on an itinerary |
| | `cancel_flight_booking` | Cancel an active flight reservation and check refund/credit rules |
| | `check_seat_map` | Inspect available standard and extra-legroom seats |
| | `get_airline_baggage_rules` | Check carry-on and checked bag allowances by fare tier |
| | `estimate_rail_fare` | Compare intercity rail schedules and corporate ticket fares |
| **Hotels & Ground** | `search_hotels` | Search preferred-rate business hotels near an office or airport |
| | `get_hotel_policy` | Check nightly rate caps by city tier and cancellation windows |
| | `book_hotel` | Reserve a corporate hotel room using company travel profile |
| | `cancel_hotel_booking` | Cancel an existing hotel reservation |
| | `search_airport_transfers` | Compare approved shuttle, taxi, and rideshare options |
| | `reserve_rental_car` | Book a compact/midsize corporate rental vehicle |
| **Policy & Expenses** | `check_travel_policy` | Validate trip parameters against corporate advance-booking & cabin rules |
| | `calculate_per_diem` | Calculate daily meal & incidental allowance by city, country, and trip days |
| | `submit_expense_claim` | Create an itemized expense report with receipt metadata and cost center |
| | `get_expense_status` | Check reimbursement approval and payout status |
| | `request_manager_approval` | Trigger out-of-policy exception approval workflow |
| | `get_cost_center_budget` | Check remaining QTD travel budget for a department cost center |
| | `list_preferred_vendors` | List contracted airlines, hotel chains, and car agencies |
| | `get_visa_requirements` | Check business visa and passport validity rules by nationality & destination |
| | `convert_currency_corporate` | Convert foreign expenses using official corporate accounting FX rates |

---

## 4. The 4-Prompt Live Demo Script & Expected Flow

The demo script (`demo/run_demo.py`) executes the **exact same 4 prompts** through **Baseline Mode** and **Token-Guard Proxy Mode**, printing wire-payload breakdowns after every turn:

| Turn | User Prompt | What This Proves in the Meeting | Baseline Mode (22 Schemas Sent) | Token-Guard Proxy Mode |
| :--- | :--- | :--- | :--- | :--- |
| **1** | *"Hi! What can you help me with for upcoming business trips?"* | **Zero-tool turn waste:** Pure greeting still transmits all 22 full JSON schemas. | ~4,800–5,500 schema tokens sent for 0 tool calls | ~320 static proxy tokens (**~94% saved**) |
| **2** | *"Use `calculate_per_diem` to check the meal allowance for 4 days in London, UK."* | **Debunks the "tool name in prompt" myth:** Naming `calculate_per_diem` in text still sends all 22 schemas in Baseline Mode. | ~9,600–11,000 schema tokens across tool call + answer | Searches & loads only `calculate_per_diem` (**~86% saved**) |
| **3** | *"Search flights from BLR to SEA next Tuesday and check our corporate travel policy for international flights."* | **Multi-tool workflow:** Agent discovers and invokes only `search_flights` + `check_travel_policy` while keeping the other 20 schemas out of context. | ~14,400–16,500 schema tokens across reasoning turns | Loads only 2 relevant schemas (**~82% saved**) |
| **4** | *"Great, thanks! Summarize my options."* | **Follow-up turn waste:** No new tools needed, yet Baseline re-sends all 22 schemas again. | ~4,800–5,500 schema tokens | ~320 static proxy tokens (**~94% saved**) |

---

## 5. Target Repository Structure

The new demo and runtime proxy live cleanly inside `demo/` so your existing CLI, GitHub Action, and Azure Pipelines definitions remain intact and integrated:

```text
mcp-token-guard/
├── .github/
│   └── workflows/
│       ├── mcp-token-guard.yml          # Existing CI workflow
│       └── token-guard.yml              # CI gate validating tool manifests
├── azure-pipelines/
│   └── mcp-token-guard.yml              # Azure DevOps pipeline integration
├── action.yml                           # GitHub Action definition
├── cli.py                               # Existing static CI CLI auditor
├── mcp_token_guard.py                   # Core tiktoken budget & linting engine
├── enterprise_tools.py                  # Existing sample definitions
├── ARCHITECTURE_AND_DEMO_PLAN.md        # This architecture & demo blueprint
└── demo/
    ├── __init__.py
    ├── travel_mcp_server.py             # Realistic 22-tool Corporate Travel & Expense MCP server
    ├── export_manifest.py               # Exports travel server schemas -> tools_manifest.json for CI check
    ├── payload_inspector.py             # Captures outbound LLM payload & counts prompt vs. schema tokens
    ├── lazy_loader_proxy.py             # Runtime middleware exposing search_tools + call_tool
    ├── run_demo.py                      # Side-by-side 4-turn benchmark (Baseline vs. Token-Guard Proxy)
    └── README.md                        # Step-by-step commands to run CI check + live demo
```

---

## 6. Step-by-Step Implementation & Demo Execution Sequence

### Phase 1: Build the Travel MCP Server & CI Manifest Export
1. Implement `demo/travel_mcp_server.py` with the 22 Travel & Expense tools and realistic mock responses.
2. Implement `demo/export_manifest.py` to dump the raw tool definitions into `demo/tools_manifest.json`.
3. Run your existing `cli.py` against `demo/tools_manifest.json` to demonstrate **Step 4 (Shift-Left CI Detection)** flagging schema bloat before merge.

### Phase 2: Build the Payload Inspector & Lazy-Loader Proxy
1. Implement `demo/payload_inspector.py` to log exact `tiktoken` counts for `messages` vs. `tools` on every outbound request.
2. Implement `demo/lazy_loader_proxy.py` exposing only `search_tools` and `call_tool`, backed by keyword/BM25-style ranking and on-demand schema lookup.

### Phase 3: Run & Present the End-to-End Demo (`demo/run_demo.py`)
1. **Act 1 (CI Gate):** Run `python cli.py ...` on `demo/tools_manifest.json` → show upfront token footprint and policy warnings.
2. **Act 2 (Payload Proof):** Run Turn 1 & Turn 2 in Baseline Mode → show the raw payload inspector output proving that **all 22 tool schemas** are transmitted even on a greeting or when `calculate_per_diem` is named in the prompt.
3. **Act 3 (Runtime Savings):** Run the full 4-turn session in **Token-Guard Proxy Mode** → display the side-by-side comparison table, **~85–90% net schema token reduction**, **4/4 task accuracy**, and monthly cost savings at enterprise scale.