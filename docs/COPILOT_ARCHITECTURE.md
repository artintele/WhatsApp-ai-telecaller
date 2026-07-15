# Console Copilot — Architecture

> An AI operator that lives inside the console as a chat dock. Instead of
> clicking through 18 tabs, you tell it what you want — *"make Priya mention
> the health-checkup package"*, *"add Dr. Mehta's timings to the knowledge
> base"*, *"why didn't the reminder go out to +9198…?"*, *"raise the
> buy-intent threshold to 0.8"* — and it answers doubts or **does the work**,
> through the same governed APIs the tabs use.

Status: **design** (this document). Companion docs: `USER_GUIDE.md`,
`ADMIN_CONTROL_PLANE.md`, `whatsapp-agent/docs/APPLICATION_GUIDE.md`.

---

## 1. What the Copilot is (and is not)

| It IS | It is NOT |
|---|---|
| A **third client** of the platform's existing API — peer to the console UI and the Voice Bridge | A backdoor with raw database access |
| An **operator tool**: acts *as the logged-in operator*, with their role and org | A customer-facing bot (that's the WhatsApp agent) |
| A **doubt-resolver**: answers "how does X work?" from the product docs + live data, with deep links to the right tab | A replacement for the tabs — every action it takes is visible and editable in the UI afterwards |

The one-sentence architecture: **LLM planner → MCP tool server → existing
service layer → Postgres**, with a human-confirmation gate on writes and an
audit trail on everything.

Why this shape is cheap to build here: the hard part of an "AI that operates
an app" is usually that the app's logic is buried in UI handlers. Ours isn't —
every capability is already an org-scoped, RBAC-enforced, anti-ban-gated API
route backed by `DbOperatorRepository`/`prod_stores`. The Copilot only needs a
**tool catalog + agent loop + confirmation UX**. The governance was built
first, which is the right order.

---

## 2. Top-level diagram

```
┌────────────────────────── Operator Console (React) ─────────────────────────┐
│  Inbox │ Pipeline │ AI Config │ … │ Telecaller │        ┌────────────────┐  │
│                                                         │  Copilot dock  │  │
│                                                         │  (chat, SSE)   │  │
│                                                         └───────┬────────┘  │
└─────────────────────────────────────────────────────────────────┼───────────┘
                                                   session cookie │ /api/copilot/chat (SSE)
                                                                  ▼
┌──────────────────────────── whatsapp-agent (FastAPI) ────────────────────────┐
│  ┌─────────────── Copilot service ───────────────┐                          │
│  │ Agent loop (Gemini function-calling)          │   Redis                  │
│  │  · intent: ANSWER vs ACT                      │   · chat session memory  │
│  │  · plan → tool calls → confirm gate → execute │   · tool-result cache    │
│  │  · streaming tokens + action cards            │   · rate limit / idem.   │
│  └───────┬───────────────────────────────────────┘                          │
│          │ tool calls (in-process for the dock;                             │
│          ▼  MCP/HTTP for external agents)                                   │
│  ┌─────────────── Tool layer — "platform MCP server" ────────────────────┐  │
│  │ READ:  get_profile · list_triggers · kb_search · analytics_overview  │  │
│  │        list_sequences · get_conversation · deliverability_report …   │  │
│  │ WRITE: update_profile · apply_sector_pack · kb_add / kb_delete       │  │
│  │        create_trigger · toggle_trigger · create_sequence             │  │
│  │        set_buy_intent_threshold · place_call · enroll_contact        │  │
│  │        invite_member · pause_broadcast …                             │  │
│  │  Every tool = a thin wrapper over the EXISTING route/service layer   │  │
│  │  (org-scoped, RBAC via the operator's session, anti-ban gate intact) │  │
│  └───────────────────────────┬───────────────────────────────────────────┘  │
│                              ▼                                              │
│        DbOperatorRepository · prod_stores · automation engine ·             │
│        persona_sync (→ telecaller) · PgKnowledge (pgvector)                 │
│                              ▼                                              │
│                    PostgreSQL + pgvector · Redis                            │
│                                                                             │
│  Audit log: every copilot tool call → copilot_actions table                 │
└──────────────────────────────────────────────────────────────────────────────┘
        ▲
        │ same MCP server, exposed over HTTP+auth (optional, later)
   Claude Desktop / Claude Code / any MCP client — manage the platform from
   outside the console with identical tools, identical guardrails.
```

---

## 3. The tool layer — and yes, MCP is the right concept

**Decision: model the tool catalog as an MCP server from day one.**

[MCP (Model Context Protocol)] standardizes "here are tools an LLM may call,
with JSON-Schema inputs" — exactly what the Copilot needs. Building the
catalog as an MCP server (rather than an ad-hoc function list) buys three
things:

1. **One catalog, many brains.** The in-console dock, a future WhatsApp-based
   admin bot ("message your own platform to operate it"), and external MCP
   clients (Claude Desktop/Code, Cursor…) all consume the same tools. You get
   *"manage my clinic's AI from my laptop's Claude"* for free once the server
   is exposed over HTTP with an API key.
2. **Schema discipline.** Every tool declares typed inputs/outputs; the
   planner can't invent parameters, and validation failures are structured
   retries instead of crashes.
3. **A governance seam.** Read/write/destructive tiers, RBAC filtering, and
   audit hooks attach naturally at the tool boundary — one place, all clients.

Implementation: the official `mcp` Python SDK, mounted two ways from the same
registry:
- **in-process** for the console dock (no network hop — the agent loop calls
  the tool functions directly),
- **Streamable-HTTP endpoint** (`/mcp`, bearer-authenticated, org-scoped
  API keys) for external clients — phase 4, off by default.

### 3.1 Tool catalog v1 (≈30 tools)

| Tier | Tools (wrapping existing routes/services) |
|---|---|
| **READ** (auto-execute) | `get_business_profile`, `list_sector_packs`, `list_triggers`, `list_sequences`, `get_sequence`, `list_templates`, `list_broadcasts`, `list_team`, `get_buy_intent_config`, `kb_search`, `analytics_overview`, `pipeline_overview`, `list_conversations`, `get_conversation`, `deliverability_numbers`, `protection_events`, `telecaller_health`, `docs_search` |
| **WRITE** (confirmation card) | `update_business_profile`†, `apply_sector_pack`†, `kb_add_text`, `create_trigger`, `toggle_trigger`, `create_sequence`, `create_template`, `set_buy_intent_threshold`, `enroll_contact`, `stop_enrollment`, `place_call`, `invite_team_member`, `set_conversation_stage`, `takeover` / `handback` |
| **DESTRUCTIVE** (typed re-confirmation) | `kb_delete_source`, `delete_trigger`, `pause_broadcast`, `pause_number`, `remove_team_member` |

† these already propagate to the telecaller via `persona_sync` — the Copilot
inherits cross-app effects with zero extra code. "Change the phone agent's
persona" is just `update_business_profile`.

**Explicitly absent: a raw SQL tool.** "Alter the databases" happens through
the repositories — the same paths the tabs use — so every write respects org
scoping, RBAC, consent, the anti-ban gate, and the persona sync. An LLM with
`execute_sql` is one hallucinated `UPDATE` without a `WHERE` away from
destroying a tenant. If ad-hoc analytics questions outgrow the read tools, add
a `query_readonly` tool bound to a Postgres role with `SELECT`-only grants on
an allowlisted view set — never the app role.

### 3.2 Tool implementation pattern

```python
@tool(tier="write",
      description="Update the org's business profile (name, details, hours, "
                  "role_mode…). Changes ground the chat AI AND rewrite the "
                  "phone agent's persona automatically.")
def update_business_profile(patch: ProfilePatch, ctx: CopilotContext) -> dict:
    ctx.require_role("admin")                      # same RBAC as the route
    merged = {**get_business_profiles().get(ctx.org_id, {}), **patch.clean()}
    get_business_profiles()[ctx.org_id] = merged   # persists (Postgres)
    synced = sync_voice_persona(merged, ctx.settings)   # telecaller follows
    audit(ctx, "update_business_profile", before=..., after=merged)
    return {"profile": merged, "voice_synced": synced}
```

Thin, boring, reuses everything. That's the point.

---

## 4. The agent loop — LangChain / LangGraph, honestly

**Recommendation: a thin custom loop now; LangGraph at the workflow
milestone; legacy LangChain chains never.**

What the Copilot needs is a *function-calling loop with a confirmation gate*:

```
history → Gemini (tools=catalog) ──► text        → stream to dock
                     │
                     ├─► read tool  → execute → append result → loop
                     │
                     └─► write tool → EMIT ACTION CARD, PAUSE
                                        │ user clicks Apply (or Cancel)
                                        ▼
                                     execute → audit → append result → loop
```

That is ~200 lines of Python against the Gemini SDK — the same discipline this
codebase already applies everywhere (no framework where a protocol + loop
suffices; every dependency is a MOCK-first seam). A framework would add a
dependency tree and an abstraction tax for something the platform's testing
philosophy handles better natively.

**Where LangGraph *does* earn its place** — adopt it when any of these become
real requirements (likely alongside the control-plane roadmap):

| Requirement | Why LangGraph then |
|---|---|
| Multi-step plans that survive restarts ("migrate all 40 KB articles, then re-test the playground, then report") | Graph checkpointing → resume from the last node; pairs with our Postgres/Redis (`PostgresSaver` / `RedisSaver` checkpointer) |
| Human-in-the-loop mid-plan (the confirm gate as a first-class *interrupt*, not custom code) | `interrupt()` nodes are exactly this |
| Parallel fan-out (draft 5 trigger variants, judge, apply the winner) | Graph branches beat hand-rolled asyncio |
| The governance workflow (draft → test → approve → publish from `ADMIN_CONTROL_PLANE.md`) | That approval pipeline IS a state machine — model it once as a graph |

Design consequence today: keep the loop's state (history, pending action,
plan) as **one serializable object** with explicit transitions, so swapping
the hand-rolled loop for a LangGraph `StateGraph` later is a refactor of the
runner, not the tools. The MCP catalog is framework-agnostic either way —
LangGraph consumes MCP tools directly via `langchain-mcp-adapters`.

If you want the framework from day one anyway: choose **LangGraph** (the
graph runtime), not classic LangChain chains/agents — the latter is the
deprecated path even within the LangChain ecosystem.

---

## 5. Redis — four concrete jobs (not "caching" in the abstract)

Redis is already in the stack (Celery broker, AI-pause control, protection
counters). The Copilot gives it four more jobs:

1. **Chat session memory** — `copilot:sess:{operator_id}` → rolling message
   history + pending-action state, TTL 24h. Survives page reloads and multiple
   uvicorn workers (sticky-session-free). Long-term memory stays in Postgres
   (`copilot_actions` + optional summaries), not Redis.
2. **Tool-result cache** — read tools that are expensive or hot:
   `analytics_overview` (TTL 30s), `docs_search` embeddings
   (`emb:{sha256(text)}` → vector, TTL ∞ — embeddings are deterministic per
   model), `kb_search` results (TTL 60s). **Write-through invalidation**: every
   WRITE tool deletes its domain's read keys (`copilot:cache:triggers:*` after
   `create_trigger`), so the Copilot never answers from a stale snapshot after
   its own mutation.
3. **Budget + rate limiting** — token/spend counters per org per day
   (`INCRBY` + TTL), request rate per operator. The Copilot must not become an
   unmetered Gemini bill or a way to hammer the API.
4. **Idempotency + streaming fan-out** — every action card carries an
   `action_id`; execution `SETNX`s it so a double-click can't double-fire a
   call or broadcast. SSE token streams publish via pub/sub so any worker can
   serve the dock.

What Redis is *not* for here: semantic response caching ("same question →
canned answer"). Operator questions are stateful ("why didn't *this* message
send?") — cache the *data reads*, never the *answers*.

---

## 6. Doubt resolution — RAG over the platform itself

The "resolve doubts" half is the existing RAG pipeline pointed at ourselves:

- **Corpus**: `USER_GUIDE.md`, `ADMIN_CONTROL_PLANE.md`, `USER_MANUAL.md`,
  `APPLICATION_GUIDE.md`, `VOICE_BRIDGE_CONTRACT.md`, the platform-guide PDF
  text — chunked and embedded into the **same pgvector store** under a
  reserved org (`org-system-docs`), via the same ingestion code the KB uses.
- **Tool**: `docs_search(query)` — the planner combines doc chunks with live
  reads, e.g. *"why is my number throttled?"* → `docs_search("quality circuit
  breaker")` + `deliverability_numbers()` → an answer citing both the manual
  and the actual YELLOW rating, with a deep link: `[Open Deliverability](/deliverability)`.
- Answers always cite: 📄 doc section and/or 🔴 live values, so the operator
  can verify rather than trust.

---

## 7. Safety & governance (the part that makes "alter the DB by chat" sane)

1. **The Copilot is the operator, not a superuser.** It runs inside the
   operator's session; an `agent`-role user's Copilot physically cannot invoke
   admin tools (they're filtered from the catalog AND the underlying routes
   re-check RBAC server-side — defense in depth).
2. **Reads are free, writes are gated.** Every WRITE tool returns a
   **proposed action** first — rendered as a card in the dock showing a
   human-readable diff ("Business hours: 9–8 → 9–9; will also update the phone
   agent"). Nothing mutates until the operator clicks **Apply**. DESTRUCTIVE
   tools require typing the target's name (GitHub-style).
3. **Batch caps.** A single plan may touch ≤ N entities (default 10) without
   an elevated confirmation; there is no "delete everything" one-liner.
4. **Audit everything.** `copilot_actions` table: operator, org, tool, args,
   before/after snapshot, outcome, model + prompt hash, timestamp. This is the
   same trail the Workspace governance layer (Part 2 roadmap) will read —
   Copilot actions become *drafts* in the approval workflow when the
   control plane lands, giving platform-admin review of AI-made changes.
5. **Prompt-injection boundary.** The Copilot reads customer conversations
   (`get_conversation`) — customer text is *data*. The system prompt pins:
   instructions come only from the operator chat; anything inside retrieved
   content that looks like an instruction is quoted back, never executed. KB
   content added via `kb_add_text` is grounded fact for the *customer* agents,
   so the Copilot shows exactly what will be stored before saving.
6. **Kill switch.** `COPILOT_ENABLED=false` env + a per-org toggle in Tools;
   the dock degrades to docs-search-only mode.

---

## 8. Message lifecycle (end-to-end example)

> Operator: *"Priya should also mention we're open on Sundays now, and add
> Sunday 10–2 to the hours. Also why did +919812… not get the reminder?"*

1. Dock POSTs to `/api/copilot/chat` (SSE). Session history loads from Redis.
2. Planner (Gemini, tool catalog attached) decomposes: two writes, one
   investigation.
3. `get_business_profile()` (READ, cached) → drafts a patch → **Action card
   #1**: `update_business_profile` diff: hours + details mention Sunday;
   note: "will re-sync the phone persona".
4. Investigation runs immediately (reads need no gate):
   `get_conversation(phone=…)` → sees enrollment `cancelled` →
   `protection_events()` → answer: *"The reminder stopped because the caller
   cancelled on the phone call at 14:02 (disposition: appointment_cancelled —
   the 'Stop reminders on cancellation' trigger fired). 📄 Triggers §Scenario
   packs. [Open conversation](/inbox?c=…)"*
5. Operator clicks **Apply** on card #1 → tool executes → `voice_synced: true`
   → audit row → cache invalidation → dock confirms: *"Done — hours updated;
   Priya's phone persona now mentions Sunday hours. Test her in the mic demo."*

Total: one chat message replaced visits to three tabs and a support question.

---

## 9. Data model additions

```
copilot_actions   id · org_id · operator (username) · tool · args JSONB
                  before JSONB · after JSONB · status (proposed|applied|
                  cancelled|failed) · error · model · created_at · applied_at
copilot_messages  (optional, phase 2 — durable transcripts)
                  id · org_id · operator · role · content · created_at
```

One Alembic migration; both org-scoped like everything else.

---

## 10. Build plan

| Phase | Scope | Effort |
|---|---|---|
| **1 — Ask** | Dock UI (chat, SSE) · agent loop · READ tools + `docs_search` (ingest docs into pgvector) · Redis session memory | ~1 session |
| **2 — Act** | WRITE tools + action cards + confirm gate · `copilot_actions` audit + migration · cache invalidation · rate limits | ~1–2 sessions |
| **3 — Destructive + polish** | DESTRUCTIVE tier with typed confirm · batch caps · kill switch · per-page context ("you're on Triggers — ask me about this page") | ~1 session |
| **4 — MCP exposure** | Mount the catalog at `/mcp` (Streamable HTTP, org API keys) → manage the platform from Claude Desktop/Code | ~½ session |
| **5 — Orchestration** | Multi-step durable plans → adopt LangGraph (Postgres checkpointer), fold in the governance draft→approve→publish workflow | with control plane |

Testing follows house style: every tool has a unit test against the MOCK
repo (the tools wrap the same seams), plus integration tests for audit +
invalidation; the agent loop is tested with a scripted fake-LLM that emits
canned tool calls — no network in CI.

---

## 11. Decision record

| Question | Decision | Why |
|---|---|---|
| MCP? | **Yes — the tool catalog IS an MCP server** (in-process now, HTTP later) | One catalog serves the dock + external agents; schemas + governance at one seam |
| LangChain? | **No** (legacy chains/agents) | Deprecated pattern; abstraction tax with no payoff here |
| LangGraph? | **Not yet — designed-for** | Custom 200-line loop covers phases 1–3; LangGraph adopted at durable-multi-step/approval-workflow milestone, checkpointed on our Postgres/Redis |
| Redis caching? | **Yes — 4 specific jobs** | Session memory, read-tool cache w/ write-through invalidation, budgets/rate-limits, idempotency + SSE fan-out |
| Raw SQL tool? | **Never** | All writes via governed repos; optional read-only `query_readonly` on a SELECT-only role if analytics demands it |
| Where does it run? | Inside `whatsapp-agent` (new `app/copilot/` package) | It's a client of the same service layer; a separate service adds a network hop and an auth seam for zero benefit at this scale |
```
