# Local setup & usage guide

How to run the WhatsApp AI front office on your machine and how to use every
feature (with focus on the new ones: audience categories, sequences, **playbooks**,
the **content library**, and broadcasts).

There are two ways to run it:

- **A. Quick dev mode (recommended to explore)** — no database, no Redis, no API
  keys. Everything falls back to in-memory MOCK doubles. Best for clicking through
  the console.
- **B. Full stack with Docker** — real Postgres + Redis + the voice telecaller.
  Closest to production.

---

## Quickest start — one command (MOCK + preseeded data)

Prerequisites: **Python 3.11+** and **Node 18+**. From `whatsapp-agent/`:

```bash
bash scripts/dev.sh        # or:  make dev
```

That bootstraps a virtualenv, installs deps, writes a MOCK `.env` (only if you don't
already have one), builds the console, and launches everything as a single service.
Then open **http://localhost:8000** and log in:

- **Username:** `operator`   **Password:** `local-operator-pass`  (role: owner)

The in-process scheduler is on, so scheduled follow-ups actually send (to the MOCK
transport) and scheduled broadcasts activate on time. Faster restarts (skip the
frontend rebuild): `bash scripts/dev.sh --no-build` (or `make run`). Run the tests
with `make test`.

Everything below is the same thing done by hand, plus a feature-by-feature test guide.

---

## A. Quick dev mode (MOCK, no external services)

Prerequisites: **Python 3.11+** and **Node 18+**. Run everything from
`whatsapp-agent/`.

### 1. Backend (FastAPI on :8000)

```bash
cd whatsapp-agent

# one-time: create a virtualenv and install deps
python -m venv .venv
./.venv/bin/python -m pip install -q \
  "fastapi>=0.111" "uvicorn[standard]>=0.30" "pydantic>=2.7" "pydantic-settings>=2.3" \
  "httpx>=0.27" "sqlalchemy>=2.0" "alembic>=1.13" "pgvector>=0.3" "structlog>=24.1" \
  "tenacity>=8.3" "pytest>=8.2" "pytest-asyncio>=0.23" "respx>=0.21"

# one-time: a MOCK .env (git-ignored; every external dep uses an in-memory double)
cat > .env <<'ENV'
APP_ENV=local
BSP_PROVIDER=mock
DATABASE_URL=postgresql+psycopg://mock:mock@localhost:5432/wa_sales_agent
REDIS_URL=redis://localhost:6379/0
SECRET_KEY=local-dev-secret-change-me
OPERATOR_USERNAME=operator
OPERATOR_PASSWORD=local-operator-pass
PROTECTION_USE_REDIS=false
LLM_PROVIDER=mock
# Deliver scheduled follow-ups (sequences/playbooks) + activate scheduled broadcasts
# with an in-process loop — no Redis needed. Use 'celery' in production, 'off' to disable.
SEND_SCHEDULER=inprocess
SEND_POLL_INTERVAL_SECONDS=10
ENV

# run it (PYTHONPATH=. because the package isn't pip-installed)
PYTHONPATH=. ./.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Leave that running. Smoke test in another terminal: `curl http://127.0.0.1:8000/`
should return `{"service":"whatsapp-sales-agent","env":"local"}`.

### 2. Frontend (the operator console)

Two options:

**Option 1 — one service (simplest).** Build the React app once; the backend then
serves it at http://localhost:8000.

```bash
cd whatsapp-agent/web
npm install
npm run build           # outputs web/dist, which the API serves at :8000
```

Now open **http://localhost:8000**.

**Option 2 — live-reload dev server** (for editing the UI). Keep the backend
running, then:

```bash
cd whatsapp-agent/web
npm install
npm run dev             # Vite on :5173, proxies /api -> :8000
```

Open **http://localhost:5173**.

### 3. Log in

- **Username:** `operator`
- **Password:** `local-operator-pass`

The seeded `operator` account has the **owner** role, so every admin-only action
(create playbooks, import Instagram, set categories, send broadcasts) is available.

> MOCK mode ships demo data (healthcare contacts across categories, sample
> sequences, playbooks, content, and a broadcast) so every screen has something to
> show immediately.

---

## B. Full stack with Docker (Postgres + Redis + telecaller)

Prerequisite: **Docker + Docker Compose**. From the repo root:

```bash
cp whatsapp-agent/.env.example whatsapp-agent/.env   # fill what you have
cp telecaller/.env.example telecaller/.env
docker compose up --build
```

- WhatsApp console → http://localhost:8000
- Telecaller       → http://localhost:3000

This runs Postgres + Redis, applies DB migrations, and starts both apps. Real
phone calls additionally need Twilio credentials and a public `PUBLIC_URL`
(e.g. ngrok) pointing at the telecaller. The WhatsApp↔telecaller bridge works
fully locally without a tunnel.

---

## How to use the console (feature by feature)

Left-nav order below. Roles: **owner/admin** can create/edit; **agent** is
read-mostly. The `operator` demo login is owner.

### Customers — audience categories
Every WhatsApp end-user grouped by **patient-lifecycle category** (New enquiry,
Awaiting appointment, Post-appointment, Returning patient, VIP, Dormant).

- The **chips** at the top filter the list by category (with live counts).
- Change a contact's category from the **Category** dropdown in its row (admin).
- Categories drive who gets enrolled in sequences and who receives a broadcast.

### Sequences — drip follow-ups by category
Multi-step follow-ups aimed at one audience category.

1. **New follow-up sequence**: enter a name (the machine key is auto-generated),
   pick an **Audience** category, add a description.
2. Add **steps**. Each step has an **offset in hours** and a type:
   - **Free text** — sent inside the 24h WhatsApp window.
   - **Template** — an approved template, for sending outside the window.
   - Tick **"before appointment"** and use a negative offset for
     appointment-anchored reminders (e.g. −24 = T-24h).
3. Click **Create sequence**.
4. Click a sequence → **Enroll a category** to enroll every opted-in contact in
   that category in one click. Enrollments show each contact's name and next-run
   time; **Stop** halts one.

### Playbooks — event-anchored, multi-party follow-ups (the big one)
One **event** drives coordinated follow-ups to **several parties** at once, each on
its own schedule. Seeded examples: appointment booked (patient + doctor), surgery
enquiry nurture, report ready, payment due, post-op recovery, no-show.

**To author one:**
1. **New playbook**: name it and pick a **trigger event**.
2. Add a **party track** per recipient (Patient, Doctor, Caregiver, Billing,
   Front-desk). For each track add **steps**:
   - **hrs** offset + optional **"from event anchor"** (count back from the
     appointment/anchor time, e.g. −24).
   - Step type **Text**, **Template**, or **Content** — "Content" lets you attach
     a **reel or brochure** from the Content library.
3. **Create playbook.**

**To see it work:** click **Simulate** on a playbook card — it instantiates the
playbook with sample parties and shows the **coordinated timeline** (who gets what,
when, with which content). Real events also fire playbooks — e.g. booking an
appointment fires the appointment playbook automatically (see below).

### Content — the follow-up media library
Reusable **reels, brochures/PDFs, images, and links** that playbook/sequence steps
attach.

- **Import from Instagram** pulls the hospital's reels. In dev it returns sample
  reels; it goes live against the **Instagram Graph API (Business Discovery)** once
  the hospital's IG **Business** account + access token are configured (see
  "Going live" below). Import is idempotent — re-importing skips reels already in
  the library.
- **Add content** manually: pick a type, paste a URL (reel link / PDF / image),
  add a caption and **tags** (e.g. `knee_replacement`) so nurture playbooks can
  pull the right content.

### Broadcasts — campaigns with media + full details
Send a campaign to a category audience.

1. **Compose**: name, **Audience** category (shows the live recipient count),
   template, and an **attachment** — image/poster, PDF/document, video, or link
   (with caption). Set a send rate and, optionally, a **schedule** time
   (blank = send now; a future time = the campaign is "scheduled").
2. **Send / Schedule campaign.**
3. Each row shows audience, media, status, recipients, sent, block rate. Click
   **Details** for the full campaign: recipients, sent/delivered/**read**/failed,
   delivery/block/report/conversion rates, the attachment, and the timeline.

### Triggers — When → Then automations
Enable a **scenario pack** in one click, or build a rule: **When** an event happens
(new lead, stage change, call/WhatsApp intent…) **Then** do something (start a
sequence, move stage, place a call…).

### The appointment → playbook flow (two operators + the hospital)
When a patient books (via chat, the voice telecaller, or the demo), the booking:
- confirms to the patient and notifies the **doctor**,
- fires the **appointment_booked playbook** — the patient gets confirmation +
  T-24h/T-2h reminders + a post-visit check-in, and the doctor gets a booking
  notice + a pre-appointment reminder, all anchored to the appointment time.

Open **Playbooks** after a booking to see the run's coordinated timeline.

---

## Preseeded demo data (MOCK mode)

MOCK mode ships a ready-to-explore dataset so every screen is populated:

- **Customers (6)** — one per category: Asha (New enquiry), Vikram (Awaiting
  appointment), Fatima (Post-appointment), Sanjay (Returning patient), Rohit (VIP),
  Meena (Dormant, opted out).
- **Sequences (2)** — "New enquiry nurture" and "Appointment reminders" (T-24h/T-2h).
- **Playbooks (6)** — Appointment booked (patient + doctor), Surgery-enquiry nurture
  (from an ad), Report ready, Payment due, Post-op recovery, No-show recovery.
- **Content library (3)** — 2 Instagram reels + a knee-surgery brochure, tagged
  `knee_replacement`.
- **Broadcasts (1)** — a running "Free health check-up camp" with an image poster.
- **Templates** — incl. `appointment_reminder_24h` and `surgery_enquiry_welcome`
  (the compliant ad-nurture opener), both APPROVED.

## Feature test checklist

A quick tour that exercises everything, including real (MOCK) sending:

1. **Customers** — click a category chip to filter; change a contact's Category from
   the dropdown; watch the chip counts update.
2. **Sequences** — open "Appointment reminders" → **Enroll a category** (e.g. Awaiting
   appointment) → see enrollments appear with contact names.
3. **Playbooks → Simulate (see sends fire).** Click **Simulate** on "Appointment
   booked", then **Open** it. Within ~5s (the scheduler tick), the immediate items
   flip **pending → sent** (the doctor's notice, and the patient's confirmation since
   that contact has an open chat window); future reminders stay **pending**. Now
   Simulate "Surgery enquiry nurture" with a *new* number — its first step (a template)
   sends, but the free-text/reel steps show **deferred** (WhatsApp only allows
   templates until the lead replies). That deferral is the compliance rule working.
4. **Playbooks → Draft with AI.** Type a brief ("When someone enquires about knee
   surgery from our ad, welcome them, share a reel, then invite for a consult") →
   **Draft with AI** pre-fills the builder (event, template-first opener, matched
   content). Edit if you like, then **Create playbook**.
5. **Content** — **Import from Instagram** (returns sample reels in MOCK; idempotent),
   or add a link/brochure manually with tags.
6. **Broadcasts** — Compose with an Audience category + a media attachment + a
   **Schedule** time a minute in the past → it starts as `scheduled` and the scheduler
   flips it to `running` on the next tick. Click **Details** for the full delivery
   breakdown.
7. **Ad-lead auto-nurture.** Locally, exercise it via **Playbooks → Simulate** on the
   "Surgery enquiry nurture" (the live Meta webhook needs a signed payload). In
   production, a real Instagram/Meta ad lead fires it automatically.

> The scheduler polls every `SEND_POLL_INTERVAL_SECONDS` (5 in the generated `.env`),
> so allow a few seconds for pending items to flip to sent.

---

## Running the tests

```bash
cd whatsapp-agent
PYTHONPATH=. ./.venv/bin/python -m pytest tests/ -q
```

---

## Going live (beyond the MOCK demo)

MOCK mode demonstrates the flows but does not send real messages. For production
behavior:

- **Real WhatsApp sending** — set `BSP_PROVIDER=360dialog` (or Meta Cloud) with the
  BSP credentials, and `REPO_BACKEND=db` with a real `DATABASE_URL`; run Alembic
  migrations (`alembic upgrade head`). Note: the background **send workers** for
  scheduled sequences/playbooks/broadcasts are a remaining wiring step — timelines
  are computed and stored today.
- **Instagram import** — set `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_IG_USER_ID`
  (an IG **Business/Creator** account linked to a Facebook Page). Without them, the
  importer returns sample reels.
- **Meta Lead Ads** — configure the Meta webhook + `META_PAGE_ACCESS_TOKEN` so ad
  enquiries ingest automatically.

---

## Troubleshooting

- **Blank page at :8000** — you didn't build the frontend. Run `npm run build` in
  `web/`, or use the Vite dev server at :5173.
- **401 on the API** — log in first; mutations also need the CSRF cookie the login
  sets (the console handles this automatically).
- **"No space left on device"** — delete build caches; a fresh clone/session helps.
- **Port already in use** — stop the previous `uvicorn`/`vite`, or change the port.
