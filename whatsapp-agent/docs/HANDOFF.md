# artintele AI Front Office — Engineering Handoff

_Branch `claude/trusting-turing-l4wuhe` · PR #1 · **352 unit tests passing** · 18 console
pages · 16 Alembic migrations._

A complete knowledge transfer: what the system does, the **sequences/flows**, and the
**algorithms** (with exact parameters and file locations). Companion docs:
`DEV_STATUS.md` (timeline), `USER_MANUAL.md` (usage), `APPLICATION_GUIDE.md`
(architecture/API), `VOICE_BRIDGE_CONTRACT.md` (voice integration).

---

## 0. Starting baseline vs. what was added

**Baseline that already existed** (scaffold): FastAPI app, SQLAlchemy models + Alembic,
RAG pieces (classifier, fetch, LLM client Protocols), the outbound **anti-ban gate**,
BSP abstraction, a basic operator console, buy-intent scaffolding, lead rotation, and the
MOCK-first test pattern.

**Added/overhauled in this work** (the bulk of the current product):
real Gemini RAG responder + human-like delivery; the full **operator console** (18 pages);
**Smart Triggers** automation engine; operational **Sequences/Templates/Broadcasts**;
robust **CSV import**; **Phase 7 voice↔WhatsApp continuity** (bridge + triggers + scenario
packs); **multi-sector agent training** (role modes, lead-state, sector packs, openers);
**conversation memory**; and a long tail of quality fixes (grounding, simulate-reply,
graceful provider errors, realistic typing, profile-merge bug, test isolation).

---

## 1. Architecture & conventions (read first)

- **MOCK-first.** Every external dependency (LLM, embeddings, BSP, DB, Redis, voice repo)
  sits behind a Protocol with an in-memory double. Real impls are selected by env/config.
  Tests are offline + deterministic. **Keep this pattern.**
- **RAG, not fine-tuning.** Knowledge is ingested → embedded → retrieved → the LLM composes
  a grounded answer. Updating knowledge = editing sources, effective immediately.
- **Org-scoping everywhere.** Every record carries `org_id`; every repo method filters by it.
- **Config-driven providers.** `LLM_PROVIDER` (gemini|openai|groq|sarvam), `BSP_PROVIDER`,
  `VOICE_PROVIDER` (mock|http). Keys from env; `.env` git-ignored.
- **Singletons in `app/api/deps.py`.** `get_repo`, `get_knowledge`, `get_playground`,
  `get_automation_store/engine`, `get_voice_client/idempotency`, `get_business_profiles`,
  etc. The in-memory repo (`MockOperatorRepository`) backs the whole console in demo/test.
- **Commit hygiene.** One logical change per commit; SSH-signed (don't pass
  `-c commit.gpgsign=false`); tests added per change; show the diff.
- **Persistence is the honest seam:** the relational schema is real (migrations), but the
  console runs on the in-memory repo today; flipping env + `alembic upgrade head` is the
  swap. See `APPLICATION_GUIDE.md` §11.

### File map (where things live)
```
app/agent/        responder.py (master prompt + memory), openers.py, sector_packs.py,
                  playground.py, reply_engine.py (live inbound brain), tools.py
app/automation/   engine.py (When→Then), scenario_packs.py, __init__.py
app/sales/        buy_intent.py (scoring + thresholds + sector boost)
app/rag/          llm_clients.py (providers + history), classify.py, fetch.py, language.py
app/antiban/      gate.py (consent + window + pacing), pacing.py
app/protection/   inbound rate-limit/spam/bot middleware + events
app/integrations/voice_bridge/  client.py, events.py, idempotency.py
app/api/routes/   conversations, leads, onboarding, playground, mock, voice_webhook,
                  automations, sequences, broadcasts, templates, buy_intent, team, …
app/api/          deps.py (singletons + wiring), mock_data.py (the in-memory repo), schemas.py
app/db/models/    + app/db/migrations/versions/0001..0016
web/src/pages/    18 console screens   web/src/components/PlaygroundChat.tsx, AppShell.tsx
web/src/api/      client.ts, types.ts   web/src/utils/csv.ts
tests/unit/       352 tests (conftest.py has the shared-state isolation fixture)
```

---

## 2. The AI brain — algorithm (`app/agent/responder.py`, `app/agent/playground.py`)

Per inbound message:
1. **Retrieve** top-K KB chunks (`knowledge_fetch`, default `top_k=4`) for the org.
2. **Build the master system prompt** (`build_system_prompt`) specialized by:
   - `role_mode` ∈ {receptionist, sales, marketing, owner} → role goal line.
   - `lead_state` ∈ {cold, hot, existing} → behaviour guidance.
   - Rules: **memory** (greet once, never re-ask), **hard grounding** (never state fees/
     availability/doctors/slots unless in CONTEXT — defer instead of inventing), flow, tone
     (1–3 WhatsApp sentences), disclosed-AI + escalation.
   - Optional: qualification questions; **receptionist booking flow** + **safety** (ER) line;
     first-turn-only **opener**.
   - `CONTEXT` = business profile fields + retrieved chunks.
3. **Compose** via `LLMClient.complete(system, user, history, temperature=0.4)`.
4. **Grounded flag** = any chunks retrieved; citations attached.

**Conversation memory (the key fix).** `complete()` now takes `history` and threads prior
turns between the system prompt and the current message. The responder greets **only on the
first turn** (`is_first_turn = not history`); on later turns there's no greeting instruction
and the model sees the prior turns → it stops re-greeting / re-asking. History flows in from:
the Playground (frontend sends prior turns), the `/playground/chat` route, and the Inbox
`simulate_inbound` route (builds history from the conversation's messages).

**Live inbound** (`app/agent/reply_engine.py`): classify → if frustration/distress, **escalate**
(AI silent, hand to human) → else retrieve + respond → optional humanize delay → on any LLM
error, hand off (never crash the loop).

**Lead-state detection** (`SalesResponder._lead_state`): `existing` if the contact has prior
history; else `hot` if buy-intent crosses the threshold; else `cold`.

---

## 3. Buy-intent scoring — algorithm (`app/sales/buy_intent.py`)

Rule-based scorer over the classifier's emotion (swappable for a fine-tuned model via the
`BuyIntentScorer` Protocol):

| Emotion | Base weight |
|---|---|
| READY_TO_BUY | 0.90 |
| PRICE_SENSITIVE | 0.55 |
| INTERESTED | 0.35 |
| CONFUSED | 0.10 |
| NEUTRAL / FRUSTRATED / CHURN_RISK / DISTRESS | 0.0 |

- **Keyword boost:** `min(0.05 × (matched_keywords − 1), 0.10)` when base > 0 (complaints
  never drift into buy-intent).
- **Sector boost:** if the org has applied a sector pack, a hit on its hot-terms adds
  **+0.40** (capped at 1.0) and tags the signal `sector:<term>`. Registered via
  `set_org_hot_terms` on sector apply; applied inside `BuyIntentEvaluator.evaluate`.
- **Decision:** `is_buy_intent = score ≥ threshold`. Threshold default **0.6**, tunable
  per org (`set_org_threshold`, Buy-intent console page). Crossing → escalate to human.

---

## 4. Smart Triggers — algorithm (`app/automation/engine.py`)

When→Then rules, org-scoped, with per-action isolation.

- **TRIGGERS (Whens):** `new_lead`, `meta_lead`, `stage_changed`, `sequence_ended`,
  `call_completed`, `voice_intent`, `whatsapp_intent`.
- **ACTIONS (Thens):** `start_sequence`, `move_stage`, `stop_sequence`, `place_call`,
  `request_callback`.
- **`match` filter:** an automation may carry `match` (a dict); it fires only if every key
  equals the dispatch context (`context.get(k) == v`). E.g. `{"disposition": "appointment_booked"}`.

**dispatch(org, trigger, context):**
```
for a in store.list(org):
    if not a.enabled or a.when != trigger: continue
    if a.match and any(context.get(k) != v for k,v in a.match.items()): continue
    try: result = actions[a.then](org, context, a.params)   # isolated
    except: result = None                                    # never breaks the event
    record (automation_id, action, ok = result is not None)
```
Actions are wired in `deps.get_automation_engine` and resolve `get_repo()`/`get_voice_client()`
**at call time** (so a re-pointed singleton can't go stale — a real bug we fixed).

**Where triggers fire:** `leads.create_lead` + `leads.import_leads` → `new_lead` (with phone);
`conversations.set_stage` → `stage_changed`; `voice_webhook` → `call_completed`
(+`voice_intent` if intent/disposition present), `callback_requested` on a new contact →
`new_lead`; `mock.simulate_inbound` → `whatsapp_intent` (intent from classifier; `is_existing`
flag). Production schema: `automations` table + `match_conditions` (migrations 0013, 0015, 0016).

---

## 5. Sequences — algorithm (`app/api/mock_data.py: enroll_contact`)

A sequence is `{key, name, vertical, steps:[{offset_hours, text, anchor?}]}`.

**Scheduling:** on enrollment, each step's send time is computed by `_step_times`:
```
base = anchor_at if (step.anchor == "appointment" and anchor_at) else enrolled_at
send_at = base + timedelta(hours = step.offset_hours)
```
So a reminder step with `offset_hours = -24, anchor = "appointment"` fires **24h before**
the appointment. `start_sequence` threads `anchor_at` from `context.structured.appointment_time`.
Enrollment state: active / completed / paused / cancelled; `stop_sequences_for_contact`
cancels active ones. (Production: Celery/Redis workers run the fan-out; the demo computes the
schedule synchronously.)

---

## 6. Scenario packs (`app/automation/scenario_packs.py`)

Opt-in per-vertical bundles (sequences + automations with `match`), seeded idempotently via
`apply_pack`; enabled from the Triggers page:
- **hospital** — `call_completed`(disposition=appointment_booked) → confirmation + T-24h/T-2h
  anchored reminders.
- **sales** — `voice_intent`(intent=demo) → `place_call`; `call_completed`(demo_requested) →
  recap sequence.
- **education** — `new_lead` → `place_call`; `call_completed`(enquiry) → brochure sequence.
- **generic** — `whatsapp_intent`(intent=support) → `request_callback`.
- **existing_upsell** — `whatsapp_intent`(match `is_existing=true`) → renewal/upsell sequence.
- **outbound** — `new_lead` → `place_call`(nurture); `call_completed` → nurture sequence.

---

## 7. Sector packs & openers (multi-sector training)

**Sector packs** (`app/agent/sector_packs.py`): 11 verticals + generic, each with `keywords`,
`hot_signals`, `qualification_questions`, `cta`, default `role_mode`, and an `opener`.
`apply_sector` merges them onto the org profile **and** registers hot-terms with the buy-intent
scorer. API: `GET /onboarding/sectors`, `POST /onboarding/sectors/{key}/apply`.

**Openers** (`app/agent/openers.py`): sector-neutral **channel** openers (inbound_call,
whatsapp_inbound, outbound_cold, outbound_existing, missed_call, are_you_a_bot) + the per-sector
opener. `{business_name}`/`{name}` filled at render. Voice lines kept emoji-free. The first-turn
opener is injected into the system prompt. API: `GET /onboarding/openers`.

---

## 8. CSV lead import — algorithm (`web/src/utils/csv.ts`)

Client-side parse → `POST /api/leads/import`:
1. **Detect delimiter** = the candidate (`,` `\t` `;` `|`) with the most occurrences in the
   header line.
2. **Split each line** honoring double-quoted fields (RFC-4180-ish; handles `""` escapes).
3. **Header mapping:** if the first row contains a known alias, map columns — name from
   `full_name`/`name`/…, phone from `phone_number`/`phone`/`mobile`/…, or `first_name`+`last_name`.
   Handles **Facebook Lead Ads** exports.
4. **No header:** infer the phone column by shape (8–15 digits); the other column is the name.
5. **Normalize phone:** keep a leading `+`, strip non-digits; dedupe on digits-only.
6. **Skip** rows with no usable phone; show a live preview ("Detected N · skipped M").
   Backend `import_leads` dedupes by phone+org (`resolve_contact_conversation`) and fires
   `new_lead` only for genuinely new contacts.

---

## 9. Identity & unified timeline (Phase 7 Stage 1)

`resolve_contact_conversation(org, phone)` → one contact+conversation per `phone+org`,
deduping on **digits-only** (so `+9198…` and `9198…` collapse) and org-scoped. Messages carry
`channel` (`whatsapp` | `voice`, migration 0014) so call summaries and chats share one timeline
(`record_channel_message`).

---

## 10. Voice ↔ WhatsApp bridge (Phase 7) — see `VOICE_BRIDGE_CONTRACT.md`

- **Inbound** (Voice→WA): `POST /api/webhooks/voice` — HMAC-SHA256 over the raw body
  (`verify_voice_signature`, key `VOICE_WEBHOOK_SECRET`, fail-closed), idempotent on `event_id`
  (`InMemoryIdempotencyStore`), rate-limited (under `/api`). Events `call.completed` /
  `callback_requested` → record on the timeline + fire triggers.
- **Outbound** (WA→Voice): `VoiceAgent` Protocol — `place_call` / `request_callback`.
  `MockVoiceAgent` records calls in memory; `HttpVoiceAgent` posts to the real repo when
  `VOICE_PROVIDER=http`. The bridge is the **only** coupling point; the contract is model-agnostic.

---

## 11. Safety nets

- **Outbound anti-ban gate** (`app/antiban/gate.py`): every send checks consent + the 24h window
  + pacing/per-number caps. Broadcasts auto-pause on block-rate spikes; numbers warm up with a
  circuit breaker.
- **Inbound protection** (`app/protection/`): rate-limit / spam / bot screen on public endpoints.
- **LLM resilience** (`app/rag/llm_clients.py`): retries 4× on 429/5xx/network. Transient errors
  in the Playground return a human "try again" line (not a raw error); real misconfig surfaces a 502.

---

## 12. Data model & migrations

19 models incl. `automations` (Smart Triggers). Migrations 0001–0016; notable recent:
`0013` automations, `0014` messages.channel, `0015` automations voice vocab, `0016`
automations.match_conditions + whatsapp_intent. Single head (0016). Every table org-scoped.

---

## 13. Tests & how to run

- **352 unit tests**, offline/deterministic. `conftest.py` has an autouse fixture that
  snapshots/restores the business-profile + buy-intent singletons so tests can't leak state.
- Run: `PYTHONPATH=. .venv/bin/python -m pytest tests/unit -q`. Frontend: `cd web && npm run build`.
- Local run recipe + browser drive: `.claude/skills/run-app`.
- New features ship with tests; keep the suite green.

---

## 14. Known seams / good next steps
- DB-backed repos + pgvector + Redis/Celery workers (production swap).
- Unify the live `InboundProcessor` repo with the operator repo so `whatsapp_intent` (and AI
  auto-reply) run on the real webhook path, not just the mock route.
- Auto-fallback to a secondary LLM provider on Gemini 5xx (make overloads invisible).
- Length-scale the live AI reply delay (the Playground typing already does this).
- "Bump Message" as a concrete trigger+sequence; real classifier-derived `whatsapp_intent`.
- Fill real org knowledge (e.g. BGS Hospital) via Onboarding — the agent defers on anything
  ungrounded by design.

_Full commit-level history: `git log` on the branch (PR #1)._
