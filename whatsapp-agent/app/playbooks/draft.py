"""AI-drafting for playbooks: a plain-English brief -> a playbook draft.

Uses the app's configured LLM when a key is present, else a deterministic MOCK draft
so the feature works keyless. The draft is never persisted — the operator reviews and
edits it in the builder before saving. Content is auto-picked from the library by tag
as a deterministic post-step (not left to the model).

Phase: AI-drafting.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.playbooks.engine import EVENT_KEYS, ROLE_KEYS

# Keyword -> trigger event, for guessing the event in the MOCK path.
_EVENT_HINTS = [
    ("appointment", "appointment_booked"), ("booking", "appointment_booked"),
    ("enquir", "ad_enquiry"), ("ad ", "ad_enquiry"), ("lead", "ad_enquiry"),
    ("surgery", "ad_enquiry"), ("report", "report_ready"), ("payment", "payment_due"),
    ("bill", "payment_due"), ("discharge", "discharge"), ("post-op", "discharge"),
    ("recovery", "discharge"), ("no-show", "no_show"), ("missed", "no_show"),
]


def _guess_event(brief: str, event: str | None) -> str:
    if event in EVENT_KEYS:
        return event
    low = brief.lower()
    for kw, ev in _EVENT_HINTS:
        if kw in low:
            return ev
    return "ad_enquiry"


def _guess_tag(brief: str, tags: list[str]) -> str | None:
    """Pick the content tag whose words appear in the brief (e.g. 'knee' -> knee_replacement)."""
    low = brief.lower()
    for t in tags:
        if any(w and w in low for w in t.split("_")):
            return t
    return None


def _mock_draft(brief: str, event: str, tag: str | None) -> dict:
    """A sensible, template-first draft built without an LLM."""
    subject = (brief.strip().split(".")[0] or "follow-up")[:60]
    patient_steps = [
        {"offset_hours": 0, "anchor": False, "template_name": "surgery_enquiry_welcome",
         "template_language": "en", "text": None, "content_tag": None},
        {"offset_hours": 24, "anchor": False, "template_name": None, "template_language": None,
         "text": "Here's some helpful information for you.", "content_tag": tag},
        {"offset_hours": 72, "anchor": False, "template_name": None, "template_language": None,
         "text": "Would you like to book a consultation? Reply YES and we'll arrange it.",
         "content_tag": None},
    ]
    tracks = [{"role": "patient", "steps": patient_steps}]
    if event == "appointment_booked":
        tracks.append({"role": "doctor", "steps": [
            {"offset_hours": 0, "anchor": False, "template_name": None, "template_language": None,
             "text": "New booking notification.", "content_tag": None}]})
    return {"name": subject.title(), "description": brief.strip()[:200],
            "trigger_event": event, "tracks": tracks}


_SYSTEM = """You design WhatsApp follow-up "playbooks" for a hospital. A playbook has a
trigger_event and one track per party (role), each with ordered timed steps.

Rules:
- trigger_event must be one of: {events}
- role must be one of: {roles}
- Each step: offset_hours (number; negative + "anchor":true means before the appointment),
  and EITHER "text" (free text, only allowed once the patient replies) OR "template_name"
  (an approved template — use this for the FIRST step so it is compliant outside the 24h window).
- To attach a reel/brochure to a step, set "content_tag" to one of: {tags}
Reply with ONLY valid JSON: {{"name","description","trigger_event","tracks":[{{"role","steps":[{{"offset_hours","anchor","text","template_name","template_language","content_tag"}}]}}]}}"""


def _coerce(data: dict, fallback_event: str) -> dict:
    """Validate/clamp an LLM draft into the playbook shape."""
    event = data.get("trigger_event")
    if event not in EVENT_KEYS:
        event = fallback_event
    tracks = []
    for t in (data.get("tracks") or []):
        role = t.get("role")
        if role not in ROLE_KEYS:
            continue
        steps = []
        for s in (t.get("steps") or []):
            steps.append({
                "offset_hours": float(s.get("offset_hours", 0) or 0),
                "anchor": bool(s.get("anchor")),
                "text": s.get("text"),
                "template_name": s.get("template_name"),
                "template_language": s.get("template_language") or ("en" if s.get("template_name") else None),
                "content_tag": s.get("content_tag"),
            })
        if steps:
            tracks.append({"role": role, "steps": steps})
    if not tracks:
        raise ValueError("no valid tracks")
    return {"name": (data.get("name") or "Follow-up").strip()[:120],
            "description": (data.get("description") or "").strip()[:200] or None,
            "trigger_event": event, "tracks": tracks}


async def draft_playbook(brief: str, *, event: str | None, content_tags: list[str],
                         settings: Any) -> dict:
    """Draft a playbook from a brief. LLM when keyed, else a deterministic MOCK draft."""
    from app.rag.llm_clients import build_chat_client, has_llm_key

    fallback_event = _guess_event(brief, event)
    tag = _guess_tag(brief, content_tags)

    if has_llm_key(settings):
        try:
            client = build_chat_client(getattr(settings, "llm_provider", "sarvam"), settings)
            system = _SYSTEM.format(events=", ".join(sorted(EVENT_KEYS)),
                                    roles=", ".join(sorted(ROLE_KEYS)),
                                    tags=", ".join(content_tags) or "(none)")
            raw = await client.complete(system=system, user=brief, temperature=0.2)
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            return _coerce(json.loads(match.group(0) if match else raw), fallback_event)
        except Exception:  # noqa: BLE001 — any LLM/parse failure falls back to the mock draft
            pass
    return _mock_draft(brief, fallback_event, tag)


def resolve_content_tags(draft: dict, list_content) -> dict:
    """Replace each step's ``content_tag`` with a real library asset's media, in place."""
    for track in draft.get("tracks", []):
        for step in track.get("steps", []):
            tag = step.pop("content_tag", None)
            if not tag:
                continue
            assets = list_content(tag=tag)
            if assets:
                a = assets[0]
                step["media"] = {"type": a["kind"], "title": a["title"], "url": a["url"],
                                 "caption": a.get("caption"), "content_id": a["id"]}
    return draft
