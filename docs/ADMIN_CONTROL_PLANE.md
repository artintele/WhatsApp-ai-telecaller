# Control-Plane Architecture — the Workspace model

How Artintele hands this platform to hospitals, schools, and other customers so
that **each customer sees only what's relevant to them**, while Artintele keeps
Google-Workspace-style central control over provisioning and AI changes.

## 1. The model

- **Platform admin (Artintele)** — creates organizations, applies vertical
  templates, sets plan limits, publishes AI changes.
- **Org admin (the customer's manager)** — invites staff, assigns roles, edits
  business facts/hours/KB, *requests* AI behavior changes.
- **Staff (agents)** — operational surface only: Inbox, Pipeline, live calls.

## 2. Tenancy & provisioning

```
Artintele control plane
├─ Super-admin console (create/suspend orgs, plans, numbers)
├─ Vertical templates (hospital · school · realty …)
└─ AI config registry (versions · audit · rollback)
        │ create org + apply template
        ▼
Organization (e.g. Sunrise Hospital)
├─ Org admin + staff → Operator console (modules filtered by template)
└─ Org-scoped API core → Postgres+pgvector · Redis/Celery · Telecaller fleet · Twilio numbers
```

Provisioning flow ("create a Workspace domain" moment):

1. **Create org** — name, plan, WhatsApp + Twilio numbers, locale defaults.
2. **Apply a vertical template** — one bundle: sector pack (AI behavior),
   scenario pack (automations), starter KB outline, module visibility list,
   default roles.
3. **Invite the org admin** — lands in a vertical-filtered onboarding checklist.
4. **Go live** — flip from sandbox to live once Playground tests pass.

## 3. Roles & permissions (RBAC)

| Capability | Platform admin | Org owner | Org admin | Supervisor | Agent |
|---|---|---|---|---|---|
| Create/suspend orgs, plans, numbers | ✅ | — | — | — | — |
| Publish AI persona versions | ✅ | request | request | — | — |
| Edit business facts, hours, KB | ✅ | ✅ | ✅ | — | — |
| Triggers, sequences, broadcasts | ✅ | ✅ | ✅ | view | — |
| Team management | ✅ | ✅ | ✅ | — | — |
| Inbox, take-over, pipeline | — | ✅ | ✅ | ✅ | ✅ |
| Live call monitor / test calls | ✅ | ✅ | ✅ | ✅ | view |
| Analytics & exports | ✅ | ✅ | ✅ | ✅ | — |

"request" = the org drafts a change, but it goes through governance (§5) before
reaching customers — the separation between *using* the AI and *reprogramming* it.

## 4. Vertical templates & module visibility

Console navigation becomes a function of the org's enabled modules (a module
registry maps every page/feature to a key; templates enable sets of keys).

| Module | Hospital | School |
|---|---|---|
| Inbox, Pipeline, Contacts, Team | ✅ | ✅ |
| Appointments + reminder sequences | ✅ | — |
| Admissions funnel + prospectus flows | — | ✅ |
| Telecaller (confirmations/follow-ups) | ✅ | ✅ |
| Broadcasts | limited | ✅ |
| Buy-intent tuning, Deliverability, Protection | platform-admin only | platform-admin only |

Languages follow the template too (English + Hindi today; Kannada is one entry in
`telecaller/server/languages.js`).

## 5. AI governance — safe changes at scale

1. **Draft** — persona/config changes create a new *version*, never edit in place.
2. **Test** — the draft runs only in that org's Playground + test calls to staff
   numbers, side-by-side with live.
3. **Publish** — one click stamps the same version onto both the chat agent and
   the telecaller (today's persona sync is the seed of this).
4. **Audit & rollback** — every publish logged (who/when/diff); rollback =
   re-publish the previous version. In-flight calls keep the persona they started with.

Already true today: per-call persona snapshots (edits never disturb live calls)
and config saves propagating to both agents. Versioning/approvals/audit are the
layers to add.

## 6. What exists vs. what to build

| Capability | Status | Notes |
|---|---|---|
| Org-scoped data model | ✅ exists | every route/store keyed by `org_id` |
| One AI config → both agents | ✅ built | profile/sector saves push phone persona; persisted |
| Roles + hidden admin pages | ✅ exists | needs supervisor + platform-admin tiers |
| Per-call context isolation | ✅ verified | concurrent calls can't mix; events call-tagged |
| Batch dialer w/ concurrency cap | 🔶 in progress | queue + max-N-active + status endpoint |
| Telecaller multi-tenancy | 🔴 to build | personas keyed by `org_id`, chosen per call via bridge |
| Module registry + template nav | 🔴 to build | nav from org's module list; templates bundle everything |
| Control-plane console | 🔴 to build | small admin app on the same API, platform-admin role |
| Config versioning/approvals/audit | 🔴 to build | version table + publish events |
| Rate limiting to Sarvam/Gemini | 🔶 partial | required before real batch volume |
| Durable scheduling | 🔶 partial | Celery/Redis in prod mode; telecaller callback timer must move onto it |

## 7. Rollout roadmap

1. **Harden single-tenant** — batch dialer + rate limits + durable callbacks; one
   real pilot org end-to-end on real WhatsApp + real calls.
2. **Org-scoped telecaller** — personas per `org_id`; numbers mapped to orgs.
3. **Templates & module visibility** — hospital/school templates drive navigation
   and defaults; per-vertical onboarding checklist.
4. **Control plane** — provisioning, plans, governance workflow, audit console.
5. **Scale & observe** — per-org dashboards, SLAs, alerting; then self-serve if desired.
