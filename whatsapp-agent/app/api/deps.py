"""Shared API dependencies: settings, the MOCK repository, and operator auth.

Phase: 4.
"""

from __future__ import annotations

import hmac

from fastapi import Depends, HTTPException, Request, status

from app.api.mock_data import MockOperatorRepository
from app.api.schemas import OperatorOut
from app.api.ws import hub
from app.core.config import Settings, get_settings
from app.core.security import verify_session

SESSION_COOKIE = "operator_session"

_repo = None  # MockOperatorRepository | DbOperatorRepository (see get_repo)


_conversation_control = None


def get_conversation_control():
    """Process-wide shared AI-pause control (console <-> live inbound path agree)."""
    global _conversation_control
    if _conversation_control is None:
        # Redis-backed and shared across workers in prod (a pause on one worker is seen
        # by all); in-memory otherwise. Reuses the protection Redis flag/URL.
        s = get_settings()
        if s.protection_use_redis:
            import redis  # type: ignore

            from app.services.conversation_control import RedisAiControlStore

            _conversation_control = RedisAiControlStore(redis.from_url(s.redis_url))
        else:
            from app.services.conversation_control import InMemoryAiControlStore

            _conversation_control = InMemoryAiControlStore()
    return _conversation_control


def get_repo():
    """Process-wide repository. REPO_BACKEND=db selects the Postgres-backed
    implementation (production); the in-memory MOCK stays the default for
    tests and keyless demos. Both expose the same method surface."""
    global _repo
    if _repo is None:
        if get_settings().repo_backend == "db":
            from app.api.db_repo import DbOperatorRepository

            _repo = DbOperatorRepository(control=get_conversation_control())
        else:
            _repo = MockOperatorRepository(control=get_conversation_control())
    return _repo


def get_hub():
    return hub


_knowledge = None


def get_knowledge():
    """Shared (embedder, store) for ingestion + retrieval. With an LLM key set, uses
    REAL embeddings over an (initially empty) store you fill via onboarding; without a
    key, falls back to the deterministic MOCK keyword embedder + seeded demo data."""
    global _knowledge
    if _knowledge is None:
        from app.rag.llm_clients import build_embedder

        embedder = build_embedder(get_settings())
        if embedder is not None:
            if get_settings().repo_backend == "db":
                from app.api.prod_stores import PgKnowledge

                _knowledge = (embedder, PgKnowledge())
            else:
                from app.rag.fetch import InMemoryKnowledgeStore

                _knowledge = (embedder, InMemoryKnowledgeStore())
        else:
            from app.api.mock_knowledge import build_mock_knowledge

            _knowledge = build_mock_knowledge()
    return _knowledge


_meta_ingestor = None


def get_meta_ingestor():
    """MOCK Meta-leads ingestor (in-memory repo + fixture fetcher); prod uses DB + Graph."""
    global _meta_ingestor
    if _meta_ingestor is None:
        from app.integrations.meta_leads import (
            InMemoryLeadRepository,
            MetaLeadsIngestor,
            MockLeadFetcher,
            make_org_resolver,
            parse_page_org_map,
        )
        from app.sales.events import CompositeEventSink, InMemoryEventSink, LeadCreatedHandler

        s = get_settings()
        resolver = make_org_resolver(
            page_map=parse_page_org_map(s.meta_page_org_map), default_org=s.default_org_id
        )
        # lead.created fans out: record it, auto-assign via rotation, AND fire the
        # ad-enquiry nurture playbook (patient nurtured with surgery-matched content).
        rotator, _ = get_rotator()

        def _nurture_enroller(payload: dict) -> None:
            if not payload.get("wa_id"):
                return
            surgery = payload.get("surgery")
            try:
                get_repo().run_playbook(
                    payload["org_id"], trigger_event="ad_enquiry",
                    parties=[{"role": "patient",
                              "label": payload.get("full_name") or payload["wa_id"],
                              "wa_id": payload["wa_id"]}],
                    tags=[surgery] if surgery else None,
                )
            except Exception:  # noqa: BLE001 — nurture failure must not break ingestion
                pass

        events = CompositeEventSink(
            InMemoryEventSink(), LeadCreatedHandler(rotator, enroller=_nurture_enroller))
        _meta_ingestor = MetaLeadsIngestor(
            repo=InMemoryLeadRepository(), fetcher=MockLeadFetcher(),
            events=events, org_resolver=resolver,
        )
    return _meta_ingestor


_org_page_store = None


def get_org_page_store():
    """MOCK org-page store seeded with a demo page (prod uses a DB-backed store)."""
    global _org_page_store
    if _org_page_store is None:
        from app.display.store import InMemoryOrgPageStore

        _org_page_store = InMemoryOrgPageStore()
        _org_page_store.upsert(
            org_id="org-demo", slug="demo", title="Artintele — Offers & FAQ",
            markdown="# Welcome\n\nWe're **Artintele**.\n\n- Free demo available\n- Visit [our site](https://artintele.ai)\n",
        )
    return _org_page_store


_inbound_processor = None


def get_inbound_processor():
    """Inbound processor (in-memory repo + MockBSP) wired to the live RAG brain:
    grounded, human-paced replies (real LLM when a key is set, else a grounded
    summary), with frustration/distress escalating to a human. Prod swaps the
    repo + BSP factory but keeps the same RagReplyEngine.
    """
    global _inbound_processor
    if _inbound_processor is None:
        from app.agent.reply_engine import RagReplyEngine
        from app.agent.responder import build_sales_responder
        from app.bsp.factory import get_bsp
        from app.protection import get_protector
        from app.protection.engine import Protector  # noqa: F401 (type clarity)
        from app.services.inbound import InboundProcessor, InMemoryInboundRepo

        s = get_settings()
        # Single-tenant MOCK: the one WhatsApp number belongs to the operator's tenant,
        # so resolve inbound to operator_org_id — the SAME org the console keys the shared
        # AI-pause control under (falls back to default_org_id). Prod maps phone_number_id
        # -> org via a real lookup.
        default_org = s.operator_org_id or s.default_org_id
        embedder, store = get_knowledge()
        reply_engine = RagReplyEngine(
            embedder=embedder, store=store,
            responder=build_sales_responder(s, get_business_profiles),
            profiles=get_business_profiles,
        )
        # Real WhatsApp transport when BSP_PROVIDER=360dialog (else MockBSP).
        # Idempotency dedupes Meta's webhook retries so a redelivery can't double-reply
        # (in-memory here; prod uses RedisIdempotencyStore for cross-worker dedupe).
        from app.integrations.voice_bridge.idempotency import InMemoryIdempotencyStore

        _inbound_processor = InboundProcessor(
            repo=InMemoryInboundRepo(), bsp=get_bsp(s), reply_engine=reply_engine,
            org_resolver=lambda phone_number_id: default_org, protector=get_protector(),
            idempotency=InMemoryIdempotencyStore(), control=get_conversation_control(),
            app_takeover_ttl_seconds=s.ai_app_takeover_ttl_seconds,
        )
    return _inbound_processor


_outcome_recorder = None


def get_outcome_recorder():
    """MOCK outcome recorder (in-memory, seeded); prod uses DbOutcomeRepository."""
    global _outcome_recorder
    if _outcome_recorder is None:
        from app.billing.outcomes import (
            QUALIFIED_LEAD,
            InMemoryOutcomeRepository,
            OutcomeRecorder,
        )

        recorder = OutcomeRecorder(repo=InMemoryOutcomeRepository())
        recorder.record(org_id="org-demo", type=QUALIFIED_LEAD, source="seed",
                        contact_id="c1", idempotency_key="seed:c1")
        _outcome_recorder = recorder
    return _outcome_recorder


_deliverability = None


def get_deliverability_reporter():
    """MOCK deliverability SLA source (seeded); prod uses DbDeliverabilitySource."""
    global _deliverability
    if _deliverability is None:
        from app.analytics.deliverability import DeliverabilityReporter, InMemoryDeliverabilitySource

        src = InMemoryDeliverabilitySource()
        src.seed_number("org-demo", {"id": "n1", "label": "Primary", "quality_rating": "GREEN",
                                     "tier": "TIER_10K", "status": "active"},
                        {"sent": 1000, "delivered": 980, "read": 600, "answered": 120,
                         "blocked": 4, "reported": 0, "failed": 16})
        src.seed_number("org-demo", {"id": "n2", "label": "Warming-1", "quality_rating": "GREEN",
                                     "tier": "TIER_1K", "status": "warming"},
                        {"sent": 200, "delivered": 195, "read": 110, "answered": 25,
                         "blocked": 1, "reported": 0, "failed": 4})
        _deliverability = DeliverabilityReporter(source=src)
    return _deliverability


# Per-org metering plans (params here, never in business logic). Prod: billing_plans table.
_BILLING_PLANS = {
    "org-demo": {"plan_type": "outcome_based", "currency": "INR",
                 "params": {"prices": {"qualified_lead": 100, "booked_demo": 250,
                                       "conversion": 500, "recovered_payment": 1000}}},
}


def get_billing_plan(org_id: str) -> dict:
    return _BILLING_PLANS.get(org_id, {"plan_type": "per_conversation", "currency": "INR",
                                       "params": {"unit_price": 5}})


_automation_store = None
_automation_engine = None


def get_automation_store():
    """Process-wide Smart-Trigger store. DB-backed in production (REPO_BACKEND=db);
    in-memory (seeded with one demo automation) otherwise."""
    global _automation_store
    if _automation_store is None:
        from app.automation import Automation, InMemoryAutomationStore

        if get_settings().repo_backend == "db":
            from app.api.prod_stores import DbAutomationStore

            store = DbAutomationStore()
            # First boot of a fresh org: install the same default the demo has.
            if not store.list(get_settings().operator_org_id):
                store.add(Automation(id="", org_id=get_settings().operator_org_id,
                                     name="Onboard new leads", when="new_lead",
                                     then="start_sequence",
                                     params={"sequence_key": "new_enquiry_nurture"}))
            _automation_store = store
        else:
            store = InMemoryAutomationStore()
            store.add(Automation(id="auto-demo", org_id=get_settings().operator_org_id,
                                 name="Onboard new leads", when="new_lead", then="start_sequence",
                                 params={"sequence_key": "new_enquiry_nurture"}))
            _automation_store = store
    return _automation_store


def get_automation_engine():
    """Engine wired to repo-backed actions (sequences, stages) plus the voice bridge
    (place_call / request_callback). Each action stays isolated — a failure never
    breaks the event that triggered it."""
    global _automation_engine
    if _automation_engine is None:
        import uuid

        from app.automation import AutomationEngine
        from app.integrations.voice_bridge import CallbackRequest, CallRequest

        # Resolve repo/voice at action time (not captured once) so the actions always
        # use the current singletons even if a test or runtime re-points them.
        def _phone(org, ctx):
            return ctx.get("phone") or get_repo().get_contact_phone(org, ctx.get("contact_id"))

        def _ctx(ctx):
            return {"contact_id": ctx.get("contact_id"), "conversation_id": ctx.get("conv_id"),
                    "summary": ctx.get("summary", ""), "vertical": ctx.get("vertical"),
                    "fields": ctx.get("structured", {})}

        def _place_call(org, ctx, p):
            phone = _phone(org, ctx)
            if not phone:
                return None

            def _fire():
                return get_voice_client().place_call(CallRequest(
                    request_id=str(uuid.uuid4()), org_id=org, phone=phone,
                    purpose=p.get("purpose", "nurture"), context=_ctx(ctx)))

            # Optional delay ("call to confirm 60s after the WhatsApp booking") —
            # in-process timer; durable scheduling moves to Celery with the dialer.
            delay = int(p.get("delay_seconds") or 0)
            if delay > 0:
                import threading

                threading.Timer(delay, _fire).start()
                return {"scheduled": True, "delay_seconds": delay, "phone": phone}
            return _fire()

        def _request_callback(org, ctx, p):
            phone = _phone(org, ctx)
            if not phone:
                return None
            return get_voice_client().request_callback(CallbackRequest(
                request_id=str(uuid.uuid4()), org_id=org, phone=phone,
                preferred_time=p.get("preferred_time"), context=_ctx(ctx)))

        actions = {
            "start_sequence": lambda org, ctx, p: get_repo().enroll_contact(
                org, ctx.get("contact_id"), p.get("sequence_key"),
                anchor_at=(ctx.get("structured") or {}).get("appointment_time")),
            "move_stage": lambda org, ctx, p: get_repo().set_stage(
                ctx.get("conv_id"), p.get("stage"), org_id=org) if ctx.get("conv_id") else None,
            "stop_sequence": lambda org, ctx, p: get_repo().stop_sequences_for_contact(
                org, ctx.get("contact_id")),
            "place_call": _place_call,
            "request_callback": _request_callback,
        }
        _automation_engine = AutomationEngine(store=get_automation_store(), actions=actions)
    return _automation_engine


_voice_client = None
_voice_idempotency = None


def get_voice_client():
    """Voice-agent client (WA -> Voice). MOCK by default; real HTTP impl when
    ``VOICE_PROVIDER=http``. The bridge is the only coupling point to the voice repo."""
    global _voice_client
    if _voice_client is None:
        from app.integrations.voice_bridge import HttpVoiceAgent, MockVoiceAgent

        s = get_settings()
        if s.voice_provider == "http" and s.voice_agent_base_url:
            _voice_client = HttpVoiceAgent(s.voice_agent_base_url, s.voice_agent_api_key)
        else:
            _voice_client = MockVoiceAgent()
    return _voice_client


def get_voice_idempotency():
    """Process-wide idempotency store for the voice webhook (prod: Redis/DB)."""
    global _voice_idempotency
    if _voice_idempotency is None:
        from app.integrations.voice_bridge import InMemoryIdempotencyStore

        _voice_idempotency = InMemoryIdempotencyStore()
    return _voice_idempotency


_tools_config: dict | None = None


def get_tools_config() -> dict:
    """Process-wide per-org Neural-Engine tool config (enabled flags + settings).
    DB-backed (on the org profile row) in production; in-memory otherwise."""
    global _tools_config
    if _tools_config is None:
        if get_settings().repo_backend == "db":
            from app.api.prod_stores import DbToolsConfig

            _tools_config = DbToolsConfig(get_business_profiles())
        else:
            _tools_config = {}
    return _tools_config


_business_profiles: dict | None = None


def get_business_profiles() -> dict:
    """Process-wide org -> business profile map. DB-backed in production
    (business_profiles table; buy-intent tuning hydrated + mirrored there too);
    the MOCK dict below otherwise."""
    global _business_profiles
    if _business_profiles is None and get_settings().repo_backend == "db":
        from app.api.prod_stores import DbBusinessProfiles, hydrate_buy_intent

        profiles = DbBusinessProfiles()
        hydrate_buy_intent(profiles)
        _business_profiles = profiles
        return _business_profiles
    if _business_profiles is None:
        _business_profiles = {
            "org-demo": {
                "name": "Artintele Demo Academy",
                "details": "We offer an AI automation course.",
                "policies": "7-day refund policy.",
                "hours": {"mon_sat": "9am-7pm"},
                "locations": [
                    {"label": "HQ", "address": "1 MG Road, Bengaluru 560001",
                     "lat": 12.9716, "lng": 77.5946},
                ],
            }
        }
    return _business_profiles


_ingestion_service = None


def get_ingestion_service():
    """Ingestion service that writes into the SAME knowledge store the
    /knowledge/fetch endpoint reads — so ingested chunks are immediately retrievable.
    DB-backed (real kb_chunk rows, org-scoped, deduped) in production
    (REPO_BACKEND=db); in-memory otherwise. Crawler uses a real httpx client
    (SSRF-guarded); PDF/image use MOCK readers."""
    global _ingestion_service
    if _ingestion_service is None:
        from app.ingestion.service import IngestionService
        from app.ingestion.website import WebsiteCrawler

        s = get_settings()
        embedder, store = get_knowledge()
        if s.repo_backend == "db":
            from app.ingestion.writer import DbKnowledgeWriter

            writer = DbKnowledgeWriter(embedder)
        else:
            from app.ingestion.writer import InMemoryKnowledgeWriter

            writer = InMemoryKnowledgeWriter(embedder, store)
        _ingestion_service = IngestionService(
            writer=writer,
            crawler=WebsiteCrawler(),
            pdf_extractor=_build_pdf_extractor(s),
            image_reader=_build_image_reader(s),
        )
    return _ingestion_service


def _build_pdf_extractor(settings):
    """Real pypdf extractor when the lib is available; otherwise the MOCK (canned text)."""
    from app.ingestion.pdf import MockPdfExtractor, PyPdfExtractor

    try:
        import pypdf  # noqa: F401
        return PyPdfExtractor()
    except ImportError:
        return MockPdfExtractor()


def _build_image_reader(settings):
    """Real Gemini multimodal reader when a Gemini key is set; otherwise the MOCK."""
    if getattr(settings, "gemini_api_key", ""):
        from app.ingestion.image import MultimodalImageReader

        return MultimodalImageReader.from_settings(settings)
    from app.ingestion.image import MockImageReader

    return MockImageReader()


_playground = None


def get_playground():
    """MOCK playground over the SAME org knowledge store the agent uses — answers from
    the org's KB, never sends externally. Prod injects the real LLM brain as responder."""
    global _playground
    if _playground is None:
        from app.agent.playground import PlaygroundService
        from app.agent.responder import build_sales_responder

        embedder, store = get_knowledge()
        # Real grounded LLM brain when a key is set; else None -> deterministic MOCK reply.
        responder = build_sales_responder(get_settings(), get_business_profiles)
        _playground = PlaygroundService(embedder=embedder, store=store, responder=responder)
    return _playground


_channel_orchestrator = None


def get_channel_orchestrator():
    """MOCK channel orchestrator: WhatsApp (MockBSP gate) + SMS + voice doubles.

    Prod builds per-org adapters from real transports (BSP factory, SMS gateway,
    telephony) selected by config + env. Numbers stay dedicated per org.
    """
    global _channel_orchestrator
    if _channel_orchestrator is None:
        from app.bsp.providers.mock import MockBSP
        from app.channels import (
            Channel,
            ChannelOrchestrator,
            MockSmsTransport,
            MockVoiceTransport,
            SmsAdapter,
            VoiceAdapter,
            WhatsAppAdapter,
        )

        adapters = {
            Channel.WHATSAPP: WhatsAppAdapter(MockBSP()),
            Channel.SMS: SmsAdapter(MockSmsTransport(), org_name="Artintele"),
            Channel.VOICE: VoiceAdapter(MockVoiceTransport(), org_name="Artintele"),
        }
        _channel_orchestrator = ChannelOrchestrator(adapters)
    return _channel_orchestrator


_team_store = None


def get_team_store():
    """Process-wide MOCK team/operator-account store, seeded with the org owner
    (env credentials) + demo reps. Prod swaps a DbTeamStore with the same surface."""
    global _team_store
    if _team_store is None:
        s = get_settings()
        if s.repo_backend == "db":
            from app.api.prod_stores import DbTeamStore
            from app.core.security import hash_password
            from app.team import Member

            store = DbTeamStore()
            # Seed only the owner login on first boot — real teams are invited,
            # not demo-seeded, in production.
            if store.get_by_username(s.operator_username) is None:
                store.add(Member(
                    id="", org_id=s.operator_org_id, username=s.operator_username,
                    role="owner", name="Owner",
                    password_hash=hash_password(s.operator_password)
                    if s.operator_password else ""))
            _team_store = store
        else:
            from app.team import InMemoryTeamStore, seed_team_store

            store = InMemoryTeamStore()
            seed_team_store(store, owner_username=s.operator_username,
                            owner_password=s.operator_password, org_id=s.operator_org_id)
            _team_store = store
    return _team_store


_rotator = None


def get_rotator():
    """MOCK rotator over the SAME team store the console manages — so role,
    capacity, working hours and timezone set in Team management drive routing.
    Assignments stay in-memory here; prod persists them (DB-backed repo)."""
    global _rotator
    if _rotator is None:
        from app.sales.rotation import Rotator, TeamStoreRotationRepository

        repo = TeamStoreRotationRepository(get_team_store())
        _rotator = (Rotator(repo=repo), repo)
    return _rotator


def require_operator(
    request: Request, settings: Settings = Depends(get_settings)
) -> OperatorOut:
    payload = verify_session(request.cookies.get(SESSION_COOKIE), secret=settings.secret_key)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="operator session required",
            headers={"WWW-Authenticate": "Cookie"},
        )
    return OperatorOut(
        username=payload["sub"], role=payload.get("role", "operator"), org_id=payload.get("org", "")
    )


def require_demo_key(
    request: Request, settings: Settings = Depends(get_settings)
) -> None:
    """Shared-secret guard for the demo/telecaller endpoints. These are called by the
    standalone demo page and the voice telecaller service — neither holds an operator
    session — so the caller must present X-Demo-Key matching DEMO_API_KEY instead."""
    supplied = request.headers.get("X-Demo-Key") or ""
    if not hmac.compare_digest(supplied, settings.demo_api_key):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid demo key")


_buy_intent_evaluator = None


def get_buy_intent_evaluator():
    """Process-wide buy-intent evaluator (rule-based scorer + per-org threshold).
    Prod can inject a fine-tuned scorer behind the same Protocol via config."""
    global _buy_intent_evaluator
    if _buy_intent_evaluator is None:
        from app.sales.buy_intent import BuyIntentEvaluator, RuleBasedBuyIntentScorer

        _buy_intent_evaluator = BuyIntentEvaluator(RuleBasedBuyIntentScorer())
    return _buy_intent_evaluator


def require_role(*allowed: str):
    """Dependency factory: allow only the given roles. ``owner`` always passes
    (org superuser). Anything else -> 403. Use ``require_admin`` for admin mutations."""

    def _dep(operator: OperatorOut = Depends(require_operator)) -> OperatorOut:
        if operator.role != "owner" and operator.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="insufficient role for this action",
            )
        return operator

    return _dep


# Admin mutations require owner or admin; agents are read/handle-conversations only.
require_admin = require_role("admin")
