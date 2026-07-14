"""Step 2: 24h session-window check (free-form vs approved template).

Decides ``send_mode`` from the conversation's 24h window:
  * window open            -> FREEFORM  (unless a template was explicitly requested)
  * template requested     -> TEMPLATE
  * window closed, no tmpl -> BLOCK (can't legally free-form outside the window)

Phase: 1.
"""

from __future__ import annotations

from app.antiban.gate import OutboundRequest, StageResult
from app.services.conversation_router import SendMode, plan_outbound


def evaluate(req: OutboundRequest) -> StageResult:
    plan = plan_outbound(req.conversation, now=req.now)

    if req.template_name:
        return StageResult("window", True, "template send", {"send_mode": SendMode.TEMPLATE})

    if plan.window_open:
        return StageResult("window", True, plan.reason, {"send_mode": SendMode.FREEFORM})

    # Window closed and no template available -> suppress here (approved policy).
    return StageResult(
        "window",
        False,
        "outside 24h window and no approved template for a free-form intent",
        {"send_mode": SendMode.TEMPLATE},
    )
