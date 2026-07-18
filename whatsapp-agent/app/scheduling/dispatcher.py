"""Deliver due follow-up work — the piece that turns stored schedules into sends.

Sequences, playbook runs, and scheduled broadcasts all *compute* when each message
should go out; this dispatcher scans for what is now due and delivers it. It is
repo-agnostic (the MOCK and DB repos expose the same due-scan/mark surface) and
driven either by the in-process scheduler (dev) or Celery ETA tasks (prod).

Compliance rule (mirrors the anti-ban gate for contact sends, and applies the same
WhatsApp 24h-window logic to every recipient):

  * External recipients (patient / caregiver) that have opted out  -> suppressed.
  * A **free-text** step to an external recipient with **no open 24h window** ->
    deferred (WhatsApp only allows templates outside the window). It stays pending
    and goes out once the recipient replies (opening a window).
  * A **template** step -> sent regardless of window (templates are the allowed
    out-of-window message type).
  * Internal recipients (doctor / billing / staff) are first-party ops contacts:
    always deliverable.

Media (a reel/brochure) is sent as a separate media message when a window is open;
outside the window the media link rides in the template/text body (media-header
templates are a later enhancement).

Phase: send dispatcher.
"""

from __future__ import annotations

from typing import Any

from app.utils.time_windows import utcnow

# Recipients subject to consent + the 24h customer-service window.
WINDOW_ROLES = {"patient", "caregiver"}

SENT, DEFERRED, SUPPRESSED, FAILED = "sent", "deferred", "suppressed", "failed"


async def deliver_item(bsp: Any, item: dict, *, window_open: bool, contactable: bool) -> str:
    """Deliver one scheduled message; returns the outcome state.

    ``item`` carries: role, wa_id, text, template_name, template_language, media.
    """
    role = item.get("role", "patient")
    external = role in WINDOW_ROLES
    to = item.get("wa_id")
    if not to:
        return FAILED
    if external and not contactable:
        return SUPPRESSED

    has_template = bool(item.get("template_name"))
    has_text = bool(item.get("text"))
    media = item.get("media") or None

    # Out-of-window external free-text -> hold for a template or a reply.
    if external and not window_open and not has_template:
        return DEFERRED

    try:
        if has_template:
            await bsp.send_template(to=to, template_name=item["template_name"],
                                    language=item.get("template_language") or "en",
                                    components=item.get("components"))
        elif has_text:
            await bsp.send_freeform(to=to, text=item["text"])
        # Media as a separate message when a window is open (or an internal recipient).
        if media and media.get("url") and (window_open or not external):
            kind = media.get("type", "link")
            media_type = {"reel": "video", "brochure": "document", "video": "video",
                          "image": "image"}.get(kind, "document")
            await bsp.send_media(to=to, media_type=media_type, link=media["url"],
                                 caption=media.get("caption") or media.get("title"),
                                 filename=(media.get("title") if media_type == "document" else None))
    except Exception:  # noqa: BLE001 — a failed send must not stall the loop
        return FAILED
    return SENT


async def run_once(repo: Any, bsp: Any, *, org_id: str | None = None, now=None) -> dict:
    """Deliver everything due right now across playbooks, sequences, and broadcasts."""
    now = now or utcnow()
    summary = {"playbook_sent": 0, "playbook_deferred": 0, "sequence_sent": 0,
               "broadcasts_activated": 0}

    # Playbook timeline items.
    for it in repo.due_playbook_items(org_id=org_id, now=now):
        outcome = await deliver_item(bsp, it, window_open=it.get("window_open", False),
                                     contactable=it.get("contactable", True))
        repo.mark_playbook_item(it["run_id"], it["index"], outcome, now=now)
        if outcome == SENT:
            summary["playbook_sent"] += 1
        elif outcome == DEFERRED:
            summary["playbook_deferred"] += 1

    # Sequence steps (the current step of each due enrollment).
    for step in repo.due_sequence_steps(org_id=org_id, now=now):
        outcome = await deliver_item(bsp, step, window_open=step.get("window_open", False),
                                     contactable=step.get("contactable", True))
        repo.advance_sequence_enrollment(step["enrollment_id"], outcome, now=now)
        if outcome == SENT:
            summary["sequence_sent"] += 1

    # Scheduled broadcasts whose time has come -> flip to running.
    summary["broadcasts_activated"] = repo.activate_due_broadcasts(org_id=org_id, now=now)
    return summary
