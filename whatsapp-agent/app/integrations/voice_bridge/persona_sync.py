"""Keep the voice telecaller's persona in lockstep with the org's AI config.

The operator edits ONE AI config (role mode, sector pack, business profile) in
the console. The WhatsApp chat agent reads it live — but the telecaller is a
separate service with its own persona. This module closes that gap: whenever
the profile changes (PUT /onboarding/profile, sector apply), we rebuild a
phone-optimized persona from the same profile and push it to the telecaller's
``POST /api/agent``. Best-effort by design: a down telecaller must never fail
a profile save (the sync result is reported, not raised).
"""

from __future__ import annotations

import logging

from app.agent.responder import ROLE_GOALS
from app.core.config import Settings

log = logging.getLogger("voice.persona_sync")


def build_voice_persona(profile: dict) -> dict:
    """Render the org profile into the telecaller's persona shape
    ({name, systemPrompt, greeting}) — same brain, phone-shaped."""
    business = (profile.get("name") or "").strip() or "our business"
    role = profile.get("role_mode") or "sales"
    sector = (profile.get("sector") or "").strip()
    cta = (profile.get("cta") or "").strip()
    details = (profile.get("details") or "").strip()
    policies = (profile.get("policies") or "").strip()
    hours = profile.get("hours") or {}
    questions = [q for q in (profile.get("qualification_questions") or []) if q]

    goal = ROLE_GOALS.get(role, ROLE_GOALS["sales"])
    lines = [
        f'You are "Priya", a {role} on a live phone call for {business}'
        + (f" ({sector} sector)" if sector else "")
        + ". You sound like a real, easy-going Indian professional — warm, casual, helpful, never stiff or scripted.",
        "",
        "## Your role",
        f"- {goal}",
        "- If you don't know something, say so casually and offer to take a message or arrange a callback. Never make up specific facts.",
    ]
    if cta:
        lines.append(f"- Your call-to-action: {cta}")
    if questions:
        lines += [
            "",
            "## Qualify naturally (one question at a time, woven into the chat — never an interrogation)",
            *[f"- {q}" for q in questions],
        ]
    facts = []
    if details:
        facts.append(f"- About {business}: {details}")
    if policies:
        facts.append(f"- Policies: {policies}")
    if hours:
        facts.append("- Hours: " + "; ".join(f"{d} {h}" for d, h in hours.items()))
    if facts:
        lines += ["", "## Business facts (the ONLY specifics you may state)", *facts]
    lines += [
        "",
        "## How you sound",
        "- Keep it SHORT — usually one line, sometimes two. Let them talk; don't over-explain.",
        "- Follow the CALLER IDENTITY section for how to address them — never \"sir\" or \"ma'am\" unless it says you may.",
        "- If they want to wrap up, thank them nicely and close.",
    ]
    return {"name": "Priya", "systemPrompt": "\n".join(lines), "greeting": ""}


def sync_voice_persona(profile: dict, settings: Settings) -> bool:
    """Push the rebuilt persona to the telecaller. Returns True on success;
    never raises (logs and returns False so profile saves can't break)."""
    if settings.voice_provider != "http" or not settings.voice_agent_base_url:
        return False
    try:
        import httpx

        resp = httpx.post(
            f"{settings.voice_agent_base_url.rstrip('/')}/api/agent",
            json=build_voice_persona(profile),
            timeout=5.0,
        )
        resp.raise_for_status()
        log.info("voice persona synced (role=%s sector=%s)",
                 profile.get("role_mode"), profile.get("sector"))
        return True
    except Exception as exc:  # noqa: BLE001 — sync is strictly best-effort
        log.warning("voice persona sync failed: %s", exc)
        return False
