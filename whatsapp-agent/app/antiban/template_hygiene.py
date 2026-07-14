"""Step 5: template hygiene — category checks, A/B, block-rate monitoring.

Phase 1 STUB: when the send mode is TEMPLATE, require that a template name and
language are present (a real implementation will also verify the template is
APPROVED, of an allowed category, and within block-rate thresholds). Free-form
sends pass through.

Phase: 2 (stubbed for Phase 1).
"""

from __future__ import annotations

from app.antiban.gate import OutboundRequest, StageResult
from app.services.conversation_router import SendMode


def check(req: OutboundRequest, send_mode: SendMode) -> StageResult:
    if send_mode is SendMode.TEMPLATE:
        if not req.template_name:
            return StageResult("template_hygiene", False, "template required but none specified")
        if not req.template_language:
            return StageResult("template_hygiene", False, "template language missing")
    return StageResult("template_hygiene", True, "ok")
