# Voice ↔ WhatsApp Bridge — Event Contract (v1.0)

The **single coupling point** between this WhatsApp agent and the separate AI
voice-agent repo (Twilio + Gemini + Sarvam). Neither repo imports the other's
internals — they agree on the JSON below.

```
WhatsApp agent  ──(VoiceAgent client: place_call / request_callback)──▶  Voice repo
WhatsApp agent  ◀──(signed webhook: call.completed / callback_requested)──  Voice repo
```

**Model-agnostic by design.** No model/provider field appears anywhere — the voice
repo may wire Gemini 2.5 Flash + Sarvam (verifying the live model id/pricing on its
side) without any contract change.

---

## Trust, idempotency, delivery

| | Inbound (Voice → WA) | Outbound (WA → Voice) |
|---|---|---|
| Endpoint | `POST /api/webhooks/voice` (this repo) | voice repo's `…/calls`, `…/callbacks` |
| Auth | HMAC-SHA256 over the raw body, header `X-Voice-Signature-256: sha256=<hex>`, key `VOICE_WEBHOOK_SECRET` | `Authorization: Bearer <VOICE_AGENT_API_KEY>` |
| Idempotency | dedupe on `event_id` — redelivery returns `200 {"status":"duplicate"}` | dedupe on `request_id` (voice side) |
| Failure modes | bad/absent signature → **403**; malformed envelope → **400**; missing phone → **400** | non-2xx → client raises |

All secrets come from env (`VOICE_WEBHOOK_SECRET`, `VOICE_AGENT_BASE_URL`,
`VOICE_AGENT_API_KEY`, `VOICE_PROVIDER`). Fail-closed: an unset webhook secret
rejects every inbound event.

Cross-channel sends triggered by these events still obey **consent, the 24h window,
and the anti-ban gate**. Placing a *call* is not a WhatsApp send, so the gate doesn't
gate the call itself — only any WhatsApp message a trigger sends afterwards.

---

## Inbound: envelope (Voice → WA)

```json
{
  "event_id": "5f1c…",                 // UUID — idempotency key
  "event_type": "call.completed",      // or "callback_requested"
  "occurred_at": "2026-06-28T10:24:00Z",
  "org_id": "org-demo",
  "version": "1.0",
  "data": { /* type-specific, below */ }
}
```

### `data` for `call.completed`
| field | type | notes |
|---|---|---|
| `call_id` | string (req) | voice repo's call id |
| `phone` | string (req) | E.164; resolves contact+conversation within `org_id` |
| `direction` | `outbound`\|`inbound` (req) | |
| `outcome` | `completed`\|`no_answer`\|`busy`\|`failed`\|`voicemail` (req) | |
| `agent` | `ai`\|`human` (req) | disclosed-AI provenance |
| `duration_seconds` | int | |
| `disposition` | `appointment_booked`\|`appointment_rescheduled`\|`appointment_cancelled`\|`demo_requested`\|`enquiry`\|`callback_later`\|`not_interested`\|`info_provided`\|null | drives Stage-4 packs |
| `intent` | string\|null | drives the `voice_intent` trigger (Stage 3) |
| `transcript_summary` | string\|null | short line for the unified timeline |
| `structured` | object | vertical fields, e.g. `{appointment_time, department, product}` |
| `recording_url` | uri\|null | |
| `language` | string\|null | |

> Fires `call_completed` always; **also** fires `voice_intent` when `intent`/`disposition` is present (Stage 3).

**Example**
```json
{ "event_id":"5f1c…","event_type":"call.completed","occurred_at":"2026-06-28T10:24:00Z",
  "org_id":"org-demo","version":"1.0",
  "data":{ "call_id":"cl_88","phone":"+919812345670","direction":"outbound","outcome":"completed",
    "agent":"ai","duration_seconds":142,"disposition":"appointment_booked","intent":"book_cardiology",
    "transcript_summary":"Booked cardiology OPD, tomorrow 9:30am.","language":"en",
    "structured":{ "appointment_time":"2026-06-29T09:30:00+05:30","department":"cardiology" } } }
```

### `data` for `callback_requested`
| field | type | notes |
|---|---|---|
| `phone` | string (req) | |
| `reason` | string\|null | |
| `preferred_time` | date-time\|null | |
| `context` | string\|null | why, for the next agent |
| `intent` | string\|null | |
| `agent` | `ai`\|`human` | |

> The voice side captured a request to be reached (e.g. on WhatsApp). Resolves/creates the lead; can fire `new_lead` to start a WhatsApp follow-up (Stage 3).

---

## Outbound: WA → Voice (via the `VoiceAgent` client)

### `place_call`
```json
// request
{ "request_id":"uuid","org_id":"org-demo","phone":"+9198…",
  "purpose":"sales_demo|education_enquiry|appointment_confirm|support_callback|nurture",
  "context":{ "contact_id":"…","conversation_id":"…","summary":"…","vertical":"…","fields":{} },
  "callback_url":"https://…/api/webhooks/voice" }
// response
{ "accepted":true, "call_id":"…", "status":"queued|rejected" }
```

### `request_callback`
```json
// request
{ "request_id":"uuid","org_id":"org-demo","phone":"+9198…",
  "preferred_time":"2026-06-29T15:00:00+05:30|null",
  "context":{ "contact_id":"…","conversation_id":"…","summary":"…","vertical":"…","fields":{} } }
// response
{ "accepted":true, "callback_id":"…", "scheduled_for":"date-time|null" }
```

---

## Versioning
`version` is pinned to `"1.0"`. Additive fields (new optional keys, new enum values)
are backward-compatible. Any breaking change bumps the version and is negotiated
across both repos.

_This repo's half: `app/integrations/voice_bridge/` (client + envelope parse +
idempotency), `POST /api/webhooks/voice` (`app/api/routes/voice_webhook.py`), and the
`MockVoiceAgent` that simulates the voice repo until it's connected._
