"""
Follow-up messaging engine.

- Channel adapters for WhatsApp + SMS (Twilio) and email (SendGrid or SMTP).
  Each is *config-gated*: it sends for real when its credentials are present,
  otherwise it records the attempt as `not_configured` and the sequence
  continues. Nothing is faked.
- Sarvam-powered drafting: each message body is written by the chat model,
  personalised to the institution and the lead, with a plain-text fallback.
- A sequence (missed_call / new_lead) is a list of (channel, delay) steps.
  start_sequence() schedules them in the DB; process_due_steps() (run by the
  background poller in app.py) sends the ones that are due.
"""

import os
import time
import smtplib
from email.mime.text import MIMEText

import requests

import store
from sarvam import chat

# --------------------------------------------------------------------------- #
# Config (all optional — each channel activates when its vars are set)
# --------------------------------------------------------------------------- #
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
TWILIO_NUMBER = os.environ.get("TWILIO_NUMBER", "").strip()            # SMS sender, E.164
TWILIO_WHATSAPP_FROM = os.environ.get("TWILIO_WHATSAPP_FROM", "").strip()  # e.g. whatsapp:+14155238886

SENDGRID_API_KEY = os.environ.get("SENDGRID_API_KEY", "").strip()
FROM_EMAIL = os.environ.get("FROM_EMAIL", "").strip()
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASS = os.environ.get("SMTP_PASS", "").strip()

INSTITUTION_NAME = os.environ.get("INSTITUTION_NAME", "our institute").strip()

# Step delays (minutes from trigger). Defaults are short so a demo shows the
# whole WhatsApp -> SMS -> Email chain within a few minutes.
SEQ_DELAYS = {
    "whatsapp": float(os.environ.get("SEQ_WHATSAPP_MIN", "0")),
    "sms": float(os.environ.get("SEQ_SMS_MIN", "2")),
    "email": float(os.environ.get("SEQ_EMAIL_MIN", "5")),
}

# Order of channels in every sequence.
SEQUENCES = {
    "missed_call": ["whatsapp", "sms", "email"],
    "new_lead": ["whatsapp", "sms", "email"],
}

POLL_INTERVAL = float(os.environ.get("FOLLOWUP_POLL_SEC", "15"))


def _twilio_client():
    if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN):
        return None
    from twilio.rest import Client  # lazy import
    return Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)


# --------------------------------------------------------------------------- #
# Drafting (Sarvam) with safe fallbacks
# --------------------------------------------------------------------------- #
def draft_body(lead, channel, seq_type):
    """Write a short follow-up message for this lead/channel via Sarvam chat."""
    reason = ("they called us but we missed the call"
              if seq_type == "missed_call" else "they are a new enquiry/lead")
    interest = (lead.get("notes") or "").strip() or "our courses"
    style = "an SMS (under 300 characters, no links)" if channel == "sms" else (
        "a friendly WhatsApp message" if channel == "whatsapp" else "a short email body")
    prompt = (
        f"You write outbound follow-up messages for {INSTITUTION_NAME}, an educational "
        f"institution. Write {style} to {lead.get('name') or 'the prospective student'}. "
        f"Context: {reason}; they are interested in {interest}. Be warm, concise and "
        f"professional, invite them to reply or book a callback. Do not use markdown or "
        f"placeholders. Output only the message text."
    )
    try:
        text = chat([{"role": "user", "content": prompt}]).strip()
        if text:
            return text
    except Exception as e:  # network/model issue — fall back to a template
        print(f"[notify] draft via Sarvam failed ({e}); using fallback template")
    name = lead.get("name") or "there"
    if seq_type == "missed_call":
        return (f"Hi {name}, this is {INSTITUTION_NAME}. We missed your call — "
                f"we'd love to help with {interest}. Reply here or let us know a good time to call back.")
    return (f"Hi {name}, thanks for your interest in {INSTITUTION_NAME}. "
            f"We'd be glad to tell you about {interest}. Reply here or share a good time to talk.")


# --------------------------------------------------------------------------- #
# Channel adapters -> (status, provider_sid, error)
# --------------------------------------------------------------------------- #
def send_sms(to, body):
    client = _twilio_client()
    if not (client and TWILIO_NUMBER):
        return "not_configured", None, "TWILIO_NUMBER / credentials not set"
    try:
        msg = client.messages.create(from_=TWILIO_NUMBER, to=to, body=body)
        return "sent", msg.sid, None
    except Exception as e:
        return "failed", None, str(e)


def send_whatsapp(to, body):
    client = _twilio_client()
    if not (client and TWILIO_WHATSAPP_FROM):
        return "not_configured", None, "TWILIO_WHATSAPP_FROM / credentials not set"
    try:
        wa_to = to if to.startswith("whatsapp:") else f"whatsapp:{to}"
        msg = client.messages.create(from_=TWILIO_WHATSAPP_FROM, to=wa_to, body=body)
        return "sent", msg.sid, None
    except Exception as e:
        return "failed", None, str(e)


def send_email(to, subject, body):
    if not to:
        return "not_configured", None, "lead has no email address"
    # Prefer SendGrid if configured, else SMTP.
    if SENDGRID_API_KEY and FROM_EMAIL:
        try:
            r = requests.post(
                "https://api.sendgrid.com/v3/mail/send",
                headers={"Authorization": f"Bearer {SENDGRID_API_KEY}",
                         "Content-Type": "application/json"},
                json={
                    "personalizations": [{"to": [{"email": to}]}],
                    "from": {"email": FROM_EMAIL},
                    "subject": subject,
                    "content": [{"type": "text/plain", "value": body}],
                },
                timeout=30,
            )
            if r.status_code in (200, 202):
                return "sent", r.headers.get("X-Message-Id"), None
            return "failed", None, f"SendGrid {r.status_code}: {r.text[:200]}"
        except Exception as e:
            return "failed", None, str(e)
    if SMTP_HOST and FROM_EMAIL:
        try:
            mime = MIMEText(body)
            mime["Subject"] = subject
            mime["From"] = FROM_EMAIL
            mime["To"] = to
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
                s.starttls()
                if SMTP_USER:
                    s.login(SMTP_USER, SMTP_PASS)
                s.sendmail(FROM_EMAIL, [to], mime.as_string())
            return "sent", None, None
        except Exception as e:
            return "failed", None, str(e)
    return "not_configured", None, "no SENDGRID_API_KEY or SMTP_HOST + FROM_EMAIL"


def _send(channel, lead, body):
    if channel == "sms":
        return send_sms(lead["phone"], body)
    if channel == "whatsapp":
        return send_whatsapp(lead["phone"], body)
    if channel == "email":
        subject = f"{INSTITUTION_NAME} — following up on your enquiry"
        return send_email(lead.get("email"), subject, body)
    return "failed", None, f"unknown channel {channel}"


# --------------------------------------------------------------------------- #
# Sequence scheduling + processing
# --------------------------------------------------------------------------- #
def start_sequence(lead_id, seq_type):
    """Schedule all steps of a sequence for a lead, at their configured delays."""
    channels = SEQUENCES.get(seq_type, SEQUENCES["new_lead"])
    now = time.time()
    for ch in channels:
        store.add_step(lead_id, seq_type, ch, now + SEQ_DELAYS.get(ch, 0) * 60)
    store.set_lead_status(lead_id, "contacted")
    return channels


def process_due_steps():
    """Send every scheduled step that is now due. Called by the poller."""
    for step in store.due_steps():
        lead = store.get_lead(step["lead_id"])
        if not lead:
            store.update_step(step["id"], "skipped")
            continue
        body = draft_body(lead, step["channel"], step["seq_type"])
        status, sid, error = _send(step["channel"], lead, body)
        store.log_message(lead["id"], step["channel"], body, status,
                          provider_sid=sid, error=error)
        store.update_step(step["id"], "sent" if status == "sent" else status,
                          attempts=step["attempts"] + 1)
        print(f"[notify] lead {lead['id']} {step['channel']}: {status}"
              + (f" ({error})" if error else ""))
