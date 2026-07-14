"""Channel-selection policy — the brain that picks WhatsApp / SMS / voice per moment.

It reuses the four signals the rest of the system already produces:

  * **consent**   — ``contactable`` (from ``services.consent``); fail-closed.
  * **window**    — ``whatsapp_window_open`` + ``has_template`` (the 24h rule).
  * **reputation**— ``whatsapp_healthy`` + ``whatsapp_quality`` (the quality breaker).
  * **emotion**   — ``emotion`` / ``intent`` / ``escalate`` (the classifier).

It scores each *available* channel and returns a ranked, explainable decision.
The defining behaviour (Wedge B): when the WhatsApp number is **cooling** (RED /
paused / unhealthy) or the window is closed with no template, WhatsApp scores out
and the policy **falls back** to SMS — or escalates to a voice call when the moment
warrants it — instead of going silent.

Pure and deterministic: no I/O, no clock. The orchestrator gathers the signals and
hands them in as a ``ChannelContext``.

Phase: 5 (Stage 2 — Wedge B).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.channels.base import Channel

# Emotions / intents that justify a higher-touch (voice) reach.
_ESCALATE_EMOTIONS = frozenset({"frustrated", "distress"})
_HIGH_INTENT = frozenset({"purchase"})  # ready_to_buy -> closing call


@dataclass(slots=True)
class ChannelContext:
    """The decision inputs for one outbound moment, for one org."""

    org_id: str
    contactable: bool
    available: frozenset[Channel]
    whatsapp_window_open: bool = False
    whatsapp_healthy: bool = True
    whatsapp_quality: str = "GREEN"
    has_template: bool = False
    emotion: str = "neutral"
    intent: str = "reply"
    escalate: bool = False


@dataclass(slots=True)
class RankedChannel:
    channel: Channel
    score: float
    reason: str


@dataclass(slots=True)
class ChannelDecision:
    """The chosen channel plus the full ranking and why."""

    channel: Channel | None
    reason: str
    ranked: list[RankedChannel] = field(default_factory=list)
    fallback: bool = False  # WhatsApp was available but skipped (cooling / no window)
    escalate_to_human: bool = False


def _score_whatsapp(ctx: ChannelContext) -> RankedChannel:
    # Cooling number — drop it so the policy falls back.
    if not ctx.whatsapp_healthy:
        return RankedChannel(Channel.WHATSAPP, 0.0, "number cooling/unhealthy")
    # Window closed and no approved template -> can't legally free-form.
    if not ctx.whatsapp_window_open and not ctx.has_template:
        return RankedChannel(Channel.WHATSAPP, 0.0, "outside 24h window, no template")

    score = 100.0
    reason = "in-window free-form" if ctx.whatsapp_window_open else "approved template (out of window)"
    if not ctx.whatsapp_window_open:
        score -= 10.0  # template-only is a touch less effective than free-form
    if ctx.whatsapp_quality == "YELLOW":
        score -= 15.0
        reason += "; quality YELLOW"
    return RankedChannel(Channel.WHATSAPP, score, reason)


def _score_sms(ctx: ChannelContext) -> RankedChannel:
    # Always-on transactional fallback; below a healthy WhatsApp, above silence.
    return RankedChannel(Channel.SMS, 60.0, "always-on fallback (no window rule)")


def _score_voice(ctx: ChannelContext) -> RankedChannel:
    score = 30.0
    reason = "high-touch, reserved"
    if ctx.escalate or ctx.emotion in _ESCALATE_EMOTIONS:
        score += 90.0
        reason = "escalation: human-touch de-escalation"
    elif ctx.intent in _HIGH_INTENT:
        score += 50.0
        reason = "high purchase intent: closing call"
    return RankedChannel(Channel.VOICE, score, reason)


_SCORERS = {
    Channel.WHATSAPP: _score_whatsapp,
    Channel.SMS: _score_sms,
    Channel.VOICE: _score_voice,
}


class ChannelSelectionPolicy:
    """Stateless scorer. Construct once; ``select`` is pure over its context."""

    def select(self, ctx: ChannelContext) -> ChannelDecision:
        escalate_human = ctx.escalate or ctx.emotion in _ESCALATE_EMOTIONS

        if not ctx.contactable:
            return ChannelDecision(None, "not contactable (no consent / unsubscribed)",
                                   escalate_to_human=escalate_human)

        ranked = sorted(
            (_SCORERS[ch](ctx) for ch in ctx.available if ch in _SCORERS),
            key=lambda r: r.score,
            reverse=True,
        )
        eligible = [r for r in ranked if r.score > 0]
        if not eligible:
            return ChannelDecision(None, "no eligible channel", ranked=ranked,
                                   escalate_to_human=escalate_human)

        winner = eligible[0]
        # Fallback = WhatsApp was on the menu but lost because it scored out.
        wa = next((r for r in ranked if r.channel is Channel.WHATSAPP), None)
        fellback = (
            winner.channel is not Channel.WHATSAPP
            and wa is not None
            and wa.score == 0.0
        )
        reason = winner.reason
        if fellback:
            reason = f"fallback to {winner.channel.value}: {wa.reason}"
        return ChannelDecision(
            channel=winner.channel,
            reason=reason,
            ranked=ranked,
            fallback=fellback,
            escalate_to_human=escalate_human,
        )
