"""Operator-API response schemas (read-models).

Every model is an explicit field allowlist — no secrets, keys, or settings are ever
serialized. These are the only shapes the API returns.

Phase: 4.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class OperatorOut(BaseModel):
    username: str
    role: str
    org_id: str = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class ConsentStatus(BaseModel):
    opted_in: bool
    unsubscribed: bool
    opted_in_at: datetime | None = None


class ContactSummary(BaseModel):
    id: str
    contact_label: str
    vertical: str | None = None
    consent: ConsentStatus
    last_emotion: str | None = None
    last_intent: str | None = None


class ConsentEventOut(BaseModel):
    event_type: str
    source: str
    occurred_at: datetime | None = None


class ContactDetail(ContactSummary):
    consent_events: list[ConsentEventOut] = []
    tags: list[str] = []


class MessageOut(BaseModel):
    id: str
    direction: str
    channel: str = "whatsapp"  # 'whatsapp' | 'voice' (shared timeline)
    type: str
    body: str | None = None
    status: str | None = None
    sent_by: str | None = None
    language: str | None = None
    emotion: str | None = None
    created_at: datetime | None = None
    # Present on inbound messages: {score, threshold, is_buy_intent} (Phase 6).
    buy_intent: dict | None = None


class ConversationSummary(BaseModel):
    id: str
    contact_id: str
    contact_label: str
    vertical: str | None = None
    state: str
    window_open: bool
    window_expires_at: datetime | None = None
    last_inbound_at: datetime | None = None
    last_outbound_at: datetime | None = None
    assigned_to: str | None = None
    ai_enabled: bool = True
    stage: str = "new_lead"
    last_emotion: str | None = None
    last_intent: str | None = None


class StageRequest(BaseModel):
    stage: str


class AssignMemberRequest(BaseModel):
    member: str | None = None


class CreateLeadRequest(BaseModel):
    name: str = ""
    phone: str
    vertical: str | None = None


class ImportLeadsRequest(BaseModel):
    rows: list[dict] = []


class ConversationDetail(ConversationSummary):
    contact: ContactSummary
    messages: list[MessageOut] = []


class ReplyRequest(BaseModel):
    text: str = ""
    kind: str = "text"          # text | media | payment_link | location
    media_url: str | None = None
    amount: int | None = None   # payment_link: minor units
    description: str | None = None
    location_label: str | None = None


class AiToggleRequest(BaseModel):
    enabled: bool


class TypingRequest(BaseModel):
    state: str = "on"           # on | off


class ReplyResult(BaseModel):
    message: MessageOut
    disposition: str
    reason: str
    blocked_by: str | None = None


class EnrollmentCounts(BaseModel):
    active: int = 0
    completed: int = 0
    cancelled: int = 0
    paused: int = 0


class SequenceOut(BaseModel):
    id: str
    key: str
    name: str
    vertical: str | None = None
    is_active: bool
    steps_count: int
    enrollments: EnrollmentCounts


class StepOut(BaseModel):
    index: int
    offset_hours: float
    has_text: bool
    template_name: str | None = None


class SequenceDetail(SequenceOut):
    steps: list[StepOut] = []


class EnrollmentOut(BaseModel):
    id: str
    sequence_id: str
    contact_id: str
    state: str
    current_step: int
    next_run_at: datetime | None = None
    enrolled_at: datetime | None = None
    completed_at: datetime | None = None


class BroadcastRates(BaseModel):
    delivery: float = 0.0
    block: float = 0.0
    report: float = 0.0
    conversion: float = 0.0


class BroadcastOut(BaseModel):
    id: str
    name: str
    vertical: str | None = None
    status: str
    send_rate_per_minute: int | None = None
    total_recipients: int = 0
    sent: int = 0
    delivered: int = 0
    failed: int = 0
    rates: BroadcastRates
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class TemplateOut(BaseModel):
    id: str
    name: str
    language: str
    category: str
    status: str  # Meta approval status
    quality_rating: str | None = None
    block_rate: float = 0.0
    report_rate: float = 0.0
    sent: int = 0
    delivered: int = 0


class TemplateDetail(TemplateOut):
    body_text: str
    components_summary: str = ""


class BroadcastDetail(BroadcastOut):
    template_id: str | None = None
    per_template: list[TemplateOut] = []


class WarmupState(BaseModel):
    state: str
    started_at: datetime | None = None
    cap: int | None = None


class CircuitBreaker(BaseModel):
    state: str  # ok | throttled | paused
    reason: str | None = None


class NumberOut(BaseModel):
    id: str
    label: str | None = None
    display_phone: str
    waba_id: str | None = None
    status: str
    quality_rating: str
    messaging_limit_tier: str | None = None
    daily_send_cap: int | None = None
    warmup: WarmupState
    circuit_breaker: CircuitBreaker


class QualityEventOut(BaseModel):
    event_type: str
    old_value: str | None = None
    new_value: str | None = None
    occurred_at: datetime | None = None


class NumberDetail(NumberOut):
    recent_quality_events: list[QualityEventOut] = []


class AnalyticsTotals(BaseModel):
    contacts: int = 0
    conversations_open: int = 0
    conversations_handoff: int = 0


class AnalyticsMessaging(BaseModel):
    sent: int = 0
    delivered: int = 0
    read: int = 0
    blocked: int = 0
    reported: int = 0
    converted: int = 0


class AnalyticsRates(BaseModel):
    delivery: float = 0.0
    read: float = 0.0
    block: float = 0.0
    report: float = 0.0
    conversion: float = 0.0


class AnalyticsNumbers(BaseModel):
    active: int = 0
    warming: int = 0
    paused: int = 0


class AnalyticsOverview(BaseModel):
    totals: AnalyticsTotals
    messaging: AnalyticsMessaging
    rates: AnalyticsRates
    numbers: AnalyticsNumbers
    generated_at: datetime


# --- create requests --------------------------------------------------------


class StepInput(BaseModel):
    offset_hours: float = 24.0
    text: str | None = None
    template_name: str | None = None


class CreateSequenceRequest(BaseModel):
    key: str
    name: str
    vertical: str | None = None
    steps: list[StepInput] = []


class CreateBroadcastRequest(BaseModel):
    name: str
    vertical: str | None = None
    template_id: str
    segment: dict = {}
    send_rate_per_minute: int | None = None


class CreateTemplateRequest(BaseModel):
    name: str
    language: str = "en"
    category: str = "MARKETING"  # MARKETING / UTILITY / AUTHENTICATION
    body_text: str


class SimulateInboundRequest(BaseModel):
    text: str


# --- lead rotation ----------------------------------------------------------


class TeamMemberOut(BaseModel):
    id: str
    name: str
    vertical: str | None = None
    skills: list[str] = []
    weight: int = 1
    is_available: bool = True
    is_active: bool = True


class TeamMemberAccountOut(BaseModel):
    """Team member + operator account — password hash is NEVER serialized."""
    id: str
    username: str
    name: str
    role: str
    email: str | None = None
    vertical: str | None = None
    skills: list[str] = []
    working_hours: dict = {}
    timezone: str | None = None
    weight: int = 1
    max_open_leads: int = 0
    is_available: bool = True
    is_active: bool = True


class InviteMemberRequest(BaseModel):
    username: str
    name: str
    password: str
    role: str = "agent"
    email: str | None = None
    vertical: str | None = None
    skills: list[str] = []
    working_hours: dict = {}
    timezone: str | None = None
    weight: int = 1
    max_open_leads: int = 0


class UpdateMemberRequest(BaseModel):
    name: str | None = None
    role: str | None = None
    email: str | None = None
    vertical: str | None = None
    skills: list[str] | None = None
    working_hours: dict | None = None
    timezone: str | None = None
    weight: int | None = None
    max_open_leads: int | None = None
    is_available: bool | None = None
    is_active: bool | None = None


class AssignmentOut(BaseModel):
    id: str
    lead_key: str
    contact_id: str | None = None
    member_id: str | None = None
    member_name: str | None = None
    strategy: str
    status: str
    reason: str
    assigned_at: datetime


class AssignRequest(BaseModel):
    strategy: str | None = None
    vertical: str | None = None


class ReassignRequest(BaseModel):
    member_id: str | None = None
    reason: str


# --- org display page -------------------------------------------------------


class OrgPageIn(BaseModel):
    slug: str
    title: str
    markdown: str
    is_published: bool = True


class OrgPageOut(BaseModel):
    slug: str
    title: str
    markdown: str
    is_published: bool
    updated_at: datetime | None = None


# --- knowledge fetch --------------------------------------------------------


class KnowledgeFetchRequest(BaseModel):
    query: str
    top_k: int = 4
    filters: dict = {}


class CitationOut(BaseModel):
    source: str | None = None
    title: str | None = None
    source_uri: str | None = None
    chunk_index: int | None = None


class ChunkOut(BaseModel):
    content: str
    score: float
    language: str | None = None
    citation: CitationOut


class KnowledgeFetchResponse(BaseModel):
    query: str
    org_id: str
    chunks: list[ChunkOut]
