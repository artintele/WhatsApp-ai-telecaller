# artintele AI Front Office — User Manual

A step-by-step guide to every feature of the operator console. Written for the people
who run it day to day (owners, admins, agents). For architecture and the API surface,
see `APPLICATION_GUIDE.md`; for the voice bridge contract, `VOICE_BRIDGE_CONTRACT.md`.

---

## 1. Getting started

### 1.1 Sign in
1. Open the platform URL (your deployment's web address).
2. Enter your **username** and **password** and click **Sign in**.
3. You land on the **Inbox**. The left sidebar is your navigation; the top bar shows a
   **Live** indicator (green = real-time connected), a **theme toggle** (Light/Dark),
   your username, and **Sign out**.

> First-time/admin login uses the operator account configured at deploy time
> (`OPERATOR_USERNAME` / `OPERATOR_PASSWORD`). Create individual logins for your team
> from the **Team** page (§17).

### 1.2 Roles & what you can do
| Role | Can do |
|---|---|
| **Owner** | Everything (the seeded login is the owner). |
| **Admin** | Everything except owner-only actions; manages AI Config, Triggers, Templates, Broadcasts, Tools, Buy-intent, Team. |
| **Agent** | Operate Inbox & Pipeline, reply to leads, move stages — but not admin settings. |

Admin-only pages are hidden from agents (the server enforces this too). They're marked 🔒 below.

### 1.3 Light / Dark mode
Click the **Light/Dark** button in the top bar. Your choice is remembered on that device.

---

## 2. Inbox — live conversations

The cockpit for every WhatsApp conversation. Three panes: **conversation list** (left),
**thread** (middle), **contact & controls** (right).

### 2.1 Find a conversation
1. Use the **search box** (top of the list) to filter by name or phone.
2. Use the tabs to filter: **All**, **Unread** (awaiting your reply), **Needs attention**
   (escalated / hot).
3. Click a conversation to open it.

### 2.2 Read the thread
- **Contact** (grey, left) = the customer. **AI** (right) = the agent's auto-replies.
  **Human (you)** = operator replies.
- Each message shows its time; voice-call summaries appear inline on the same timeline
  (channel = voice) so a call and the chat read together.

### 2.3 AI Auto-Reply toggle
- The **AI Auto-Reply** switch (right pane) controls whether the AI answers automatically.
- **On** = autopilot: the AI replies to new inbound messages on its own.
- **Off** = a human handles it; the AI stays silent (the inbound is still recorded).

### 2.4 Take over / hand back
- **Take over** — you take the conversation; AI auto-reply turns off and the lead is
  assigned to you.
- **Hand back** — return the thread to the AI; it resumes autopilot and the thread reopens.
- When a human takes over after the AI, the handoff is disclosed to the customer
  (disclosed-AI).

### 2.5 Reply to a customer (composer)
The composer (bottom of the thread) sends four message types — pick the type, fill it, **Send**:
1. **Text** — type your message.
2. **Media** — paste a media URL (and optional caption text).
3. **Payment link** — enter an amount (₹) and a description; a hosted payment link is sent.
4. **Location** — enter a location label; your saved location is shared.

All outbound messages pass the **anti-ban gate** (consent + 24-hour window + pacing).
Typing indicators are sent automatically as you type.

### 2.6 Move a lead's stage / assign a rep
- Use the **stage** dropdown (right pane) to move the lead along the pipeline
  (new lead → contacted → demo scheduled → closed won/lost/ignored).
- Use the **assign** dropdown to give the lead to a team member.

### 2.7 Simulate an incoming message (demo)
- Click **Simulate incoming** to inject a sample customer message (it rotates through
  varied messages/languages).
- If the conversation is on autopilot and the message isn't hot/angry, the **AI replies
  automatically** within the thread.
- If the message reads as a **hot buy-intent** lead or **frustration/distress**, the AI
  stays silent and the conversation flips to **handoff** for a human — this is intended
  behavior, not a fault.

---

## 3. Dashboard — at-a-glance intelligence

1. Open **Dashboard**.
2. Read the **headline totals** (contacts, conversations) and **rates** (conversion,
   qualification).
3. The **pipeline breakdown** (donut + bars) shows how many leads sit in each stage.
4. Use the **vertical/scope** selector (if shown) to filter the numbers by business line.

---

## 4. Pipeline — the CRM board

Leads as cards grouped into stage columns: **new lead → contacted → demo scheduled →
closed won / closed lost / ignored**.

### 4.1 Move or assign a lead
- On any lead card, change the **stage** dropdown to move it, or the **owner** dropdown
  to assign a rep.

### 4.2 Add a single lead
1. Click **Add new lead**.
2. Enter **name** and **phone**, click **Create**.

### 4.3 Import leads in bulk (CSV)
1. Click **Import leads**.
2. **Upload a `.csv` file** (or paste rows into the box). It accepts a simple
   `name,phone` file **or** a full export (e.g. Facebook Lead Ads with `full_name` /
   `phone_number`) — columns are auto-detected.
3. Review the **live preview** ("Detected N leads · M skipped"). Rows without a usable
   phone are skipped; phone numbers are normalized and duplicates collapse.
4. Click **Import N**. A banner confirms "Imported N · skipped M".

> Tip: enable the **Outbound** scenario pack (§8) first if you want every imported lead
> to be auto-called and nurtured.

---

## 5. Customers — the people database

1. Open **Customers**.
2. **Search** by name or phone.
3. Each row shows vertical, **consent** (opted-in / opted-out), last emotion, last intent.
   Opted-out contacts are excluded from outbound campaigns automatically.

---

## 6. AI Config 🔒 — train your agent

The "train your AI" hub. Left = configuration; right = a live **Playground** to test as
you go. Click **Save** (top right) to persist changes.

### 6.1 Pick the agent mode
- **Agent mode** dropdown: **receptionist** (route + book), **sales** (qualify + close),
  **marketing** (offer-led), **owner** (decision-level reassurance). This changes how the
  agent behaves.

### 6.2 Apply a sector pack (fastest setup)
1. Choose your industry in the **Sector pack** dropdown (schools, training, hospitals,
   wellness, real estate, construction, hardware, travel, IT services, restaurants,
   resorts, or generic).
2. Click **Apply pack**. This fills the agent mode, qualification questions, keywords,
   a call-to-action, and the sector **opening line** for you.
3. Review the **Opening lines** preview (sector greeting + per-channel chips — hover a
   chip to see each channel's opener).
4. Click **Save**.

### 6.3 Describe the business
- **Organization name** — what the agent calls itself.
- **What does your company do?** — who you are, what you offer, tone, greeting, any sales
  instructions. (Used as grounding context.)
- **Policies (optional)** — refunds, hours, disclaimers.

### 6.4 Qualification questions
- Add the questions the AI weaves in to qualify a lead (budget, timeline, etc.). Type one
  and click **Add**; remove with the **Remove** button. The AI asks them naturally, one at
  a time — never as a form.

### 6.5 AI reply delay (humanize)
- Choose **Instant / 3s / 5s** — a short pause before the AI's auto-replies so it feels
  human, not a bot.

### 6.6 Test it (Playground panel)
- Type a message in the right-hand chat and watch the grounded reply. Each AI reply shows
  a **grounded / ungrounded** badge and source citations. **Save first** for accurate
  results. Nothing here is ever sent to a real customer.

---

## 7. Onboarding — feed the knowledge base

Everything you add here becomes searchable knowledge the AI answers from (RAG). No
retraining — changes take effect immediately.

### 7.1 Add knowledge
- **Paste text** — give it a label and paste details; click ingest.
- **Add a URL** — the page is fetched and ingested.
- **Upload a PDF** — extracted and chunked.
- **Upload an image** — read with multimodal AI (e.g. a price list photo).

### 7.2 Manage & test
- **Remove** a source you no longer want.
- **Test retrieval** — type a question and see exactly which chunks the AI would pull,
  so you can spot gaps and add sources.

> If the Playground shows **ungrounded** answers, add the missing facts here.

---

## 8. Triggers 🔒 — Smart Triggers (automation)

Automate the playbook: **When** something happens, **Then** do something — no human needed.

### 8.1 Enable a scenario pack (one click)
1. In the **Scenario packs** panel, find your industry/use-case (hospital, sales,
   education, generic support-callback, existing-customer upsell, outbound call).
2. Click **Enable**. It seeds the sequences + triggers for you.

### 8.2 Build a custom trigger
1. In **New trigger**, give it a **name**.
2. **When…** pick an event: a new lead, a Meta Ads lead, a stage change, a sequence
   finishing, a completed voice call, a voice-call intent, or a WhatsApp intent.
3. **Then…** pick an action: start a sequence, move the lead's stage, stop sequences,
   place a voice call, or request a callback.
4. Fill the action detail (sequence, stage, or call purpose).
5. Click **Create trigger**.

### 8.3 Manage triggers
- Each active trigger shows a plain-English summary. Use **Disable/Enable** to pause it,
  or **Delete** to remove it. A failing action never breaks the event that triggered it.

---

## 9. Protection — inbound defense

1. Open **Protection**.
2. Review the summary (total events, by kind) and recent **rate-limit / spam / bot**
   events with the reasons they were blocked. "All clear" means no recent threats.

This layer runs automatically on all public endpoints — there's nothing to switch on.

---

## 10. Sequences — drip follow-ups

Multi-step automated outreach that nurtures leads until they respond.

### 10.1 Build a sequence
1. In **New sequence**, enter a **key** (e.g. `pending_payment_nudge`), a **display name**,
   and a **vertical**.
2. Add **steps**: for each, set **hours after enrollment** and the **message text**. Use
   **+ Add step** for more; remove with **×**.
3. Click **Create drip**.

### 10.2 Watch enrollments
- Click a sequence to see per-contact **enrollments** (active / completed / paused /
  cancelled) and the next run time. **Stop** an active enrollment any time.

> Sequences are how scenario packs send confirmations, reminders, recaps, and brochures.
> Hospital reminders are anchored to the appointment time (T-24h / T-2h).

---

## 11. Broadcasts — segmented campaigns

### 11.1 Send a campaign
1. In **Compose**, enter a **campaign name**, pick a **vertical**, and choose an
   **APPROVED template**.
2. Click **Segment & send**.

### 11.2 Monitor & protect
- The table shows status, recipients, sent, **block rate**, and **conversion**.
- A campaign **auto-pauses** if the block rate spikes (number protection). You can also
  **Pause** manually. ("Force block spike" is a demo simulator.)

---

## 12. Templates — WhatsApp message templates

### 12.1 Review status
- The table shows each template's **approval status** (APPROVED / PENDING / REJECTED),
  quality rating, and block rate.

### 12.2 Create a template 🔒
1. In **New template**, enter a **name**, **language**, **category** (MARKETING / UTILITY
   / AUTHENTICATION), and the **body** (use `{{1}}`, `{{2}}`… for variables).
2. Click **Submit for approval**. It enters **PENDING** until WhatsApp approves it; only
   APPROVED templates can be broadcast.

---

## 13. Deliverability — keep numbers healthy

1. Open **Deliverability**.
2. For each sending number, review **quality rating**, messaging-limit tier, warm-up
   state, and circuit-breaker status.
3. **Pause / resume** a number; a cooling number auto-pauses to protect your reputation.
   ("Quality dip" is a demo simulator.)

---

## 14. Analytics

1. Open **Analytics** for deeper reporting: the pipeline funnel, protection analytics,
   and outcome metrics (booked demos, qualified leads, conversions).

---

## 15. Tools 🔒 — Neural Engine modules

1. Open **Tools**.
2. Toggle the automation modules on/off: Auto Follow-Up, Bulk Message, Bump Message,
   Email Connect, Lead Data extraction, Sales Agent, Scheduling Agent, and the Neural
   Customizer (request bespoke logic).
3. Some modules expose settings — set them inline.

---

## 16. Buy intent 🔒 — tune hot-lead detection

1. Open **Buy intent**.
2. Set the **threshold** (0–1). Higher = only the hottest leads escalate (fewer handoffs);
   lower = escalate more eagerly.
3. Use the **score tester**: paste a sample message to see its score and whether it would
   count as buy-intent. (Applying a sector pack also makes the scorer recognize that
   sector's hot keywords.)

When an inbound crosses the threshold, the hot lead is escalated to a human (and can
trigger a callback/place-call automation).

---

## 17. Team 🔒 — your people

### 17.1 Invite a member
1. Click to add a member; set **username**, **name**, **password**, and **role**
   (owner/admin/agent).
2. Optionally set **email**, **vertical**, **timezone**, **working hours**, and
   **max open leads** (capacity).

### 17.2 Manage
- Change a member's **role** or **availability**, or remove them. Capacity, timezone, and
  working hours drive **lead rotation** (who gets assigned new leads).

---

## 18. Voice ↔ WhatsApp continuity

The platform connects to a separate AI **voice agent** so calls and chats are one journey.
(Setup is configuration-level; the day-to-day shows up in Triggers, Sequences, and the
unified Inbox timeline.)

- **A call leads to WhatsApp:** when a voice call completes (e.g. an appointment booked),
  a trigger sends a WhatsApp confirmation + reminders, or a recap.
- **WhatsApp leads to a call:** a trigger can place a call or request a callback (e.g. on a
  hot lead, an imported lead, or a "talk to support" message).
- **One timeline:** call summaries appear in the Inbox thread alongside chat messages.

Enable the per-sector packs in **Triggers** (§8) to switch these flows on. The voice
agent is a separate system connected through a signed, secured bridge.

---

## 19. Common workflows (recipes)

**Set up a new business in 5 minutes**
1. **AI Config** → apply your **sector pack** → fill **Organization name** + **What you
   do** → **Save**.
2. **Onboarding** → add your brochure/price list (PDF/URL/text) → **Test retrieval**.
3. **Playground** → chat to confirm answers are **grounded**; add sources for any gaps.
4. **Triggers** → enable the relevant scenario pack(s).
5. **Team** → invite your reps and set capacity.

**Handle a hot lead**
- The AI detects buy-intent → escalates → the lead appears under **Needs attention** in
  the Inbox and is assigned by rotation → the rep **takes over** and replies, or a
  **place-call** trigger rings them.

**Run an outreach campaign**
- **Templates** → create & get a template approved → **Broadcasts** → compose a segmented
  campaign on that template → monitor block rate on **Deliverability**.

**Import and work a lead list**
- **Pipeline** → **Import leads** (CSV) → (optional) the **Outbound** pack calls + nurtures
  each new lead → work them through the stages.

---

## 20. Tips & troubleshooting

- **"The AI didn't reply to a message."** That's by design when the message is a hot
  buy-intent lead or shows frustration/distress, or when AI Auto-Reply is off / a human
  took over — those route to a person. Neutral questions get an instant AI reply.
- **"Answers say 'I'm not sure'/ungrounded."** Add the missing facts in **Onboarding**;
  the AI only answers from your knowledge base (it never invents prices or policies).
- **Partial profile edits are safe.** Saving one field in AI Config won't wipe the others.
- **Opted-out contacts** are automatically excluded from outbound.
- **Only APPROVED templates** can be broadcast; new ones start as PENDING.
- **Agents can't see admin pages** (AI Config, Triggers, Tools, Buy-intent, Team) — ask an
  owner/admin if you need a change there.

---

## 21. Permissions quick reference

| Page | Agent | Admin / Owner |
|---|---|---|
| Inbox, Pipeline, Customers, Dashboard, Onboarding, Playground, Sequences, Broadcasts, Templates (view), Protection, Deliverability, Analytics, Tools (view) | ✅ | ✅ |
| AI Config, Triggers (create/edit), Templates (create), Buy-intent (tune), Team, Tools (toggle) | — | ✅ |

_For deployment/configuration (env vars, providers, the voice bridge), see the admin
docs: `APPLICATION_GUIDE.md` and `VOICE_BRIDGE_CONTRACT.md`._
