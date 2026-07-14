"""Small live pilot: send ONE approved template to ONE warmed number, via the gate.

Run this against a single warmed number to validate the end-to-end path (consent ->
window -> quality -> pacing -> template -> BSP) BEFORE scaling broadcast volume.

    # dry-run (MOCK BSP, no network) — safe anywhere:
    python -m scripts.pilot --to 9198XXXXXXXX --template appointment_reminder_24h --dry-run

    # live (real 360dialog key from env): omit --dry-run
    python -m scripts.pilot --to 9198XXXXXXXX --template appointment_reminder_24h --language hi

``run_pilot`` is importable and unit-tested in dry-run.
"""

from __future__ import annotations

import argparse
import asyncio
import uuid
from datetime import datetime
from typing import Any

from app.antiban.gate import GateResult, OutboundRequest, send_outbound
from app.antiban.pacing import WarmupPacer
from app.antiban.quality_watch import NumberQualityWatch
from app.utils.time_windows import utcnow


def _warmed_number(phone_number_id: str):
    from app.db.models.number import Number

    return Number(id=uuid.uuid4(), phone_number_id=phone_number_id, display_phone=phone_number_id,
                  status="active", quality_rating="GREEN", messaging_limit_tier="TIER_1K",
                  daily_send_cap=50)


def _opted_in_contact(to: str, vertical: str):
    from app.db.models.contact import Contact

    return Contact(id=uuid.uuid4(), wa_id=to, vertical=vertical, is_opted_in=True, is_unsubscribed=False)


async def run_pilot(
    *,
    contact: Any,
    number: Any,
    bsp: Any,
    template_name: str,
    language: str = "en",
    components: list[dict] | None = None,
    now: datetime | None = None,
) -> GateResult:
    """Send one template through the gate using a single-number pool."""
    req = OutboundRequest(
        contact=contact, conversation=None, intent="pilot",
        template_name=template_name, template_language=language, components=components,
        now=now or utcnow(),
    )
    return await send_outbound(
        req, bsp=bsp, pacer=WarmupPacer(numbers=[number]), quality_watch=NumberQualityWatch(number)
    )


async def _main(args: argparse.Namespace) -> GateResult:
    if args.dry_run:
        from app.bsp.providers.mock import MockBSP

        bsp = MockBSP()
        number = _warmed_number("PILOT_NUMBER")
    else:
        from app.bsp.factory import get_bsp
        from app.core.config import get_settings

        settings = get_settings()
        bsp = get_bsp(settings)
        number = _warmed_number(settings.whatsapp_phone_number_id or "PILOT_NUMBER")

    contact = _opted_in_contact(args.to, args.vertical)
    return await run_pilot(contact=contact, number=number, bsp=bsp,
                           template_name=args.template, language=args.language)


def main() -> None:
    parser = argparse.ArgumentParser(description="Send one pilot template via the gate.")
    parser.add_argument("--to", required=True, help="recipient wa_id (international digits, no +)")
    parser.add_argument("--template", required=True, help="approved template name")
    parser.add_argument("--language", default="en")
    parser.add_argument("--vertical", default="education", choices=["education", "bfsi"])
    parser.add_argument("--dry-run", action="store_true", help="use MOCK BSP (no network)")
    args = parser.parse_args()

    result = asyncio.run(_main(args))
    print(f"disposition={result.disposition.value} blocked_by={result.blocked_by} "
          f"mode={result.send_mode} wamid={getattr(result.send_result, 'message_id', None)}")


if __name__ == "__main__":
    main()
