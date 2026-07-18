"""SQLAlchemy models. Importing this package registers every table on
``Base.metadata`` (used by Alembic autogenerate and by the app at runtime).
"""

from app.db.models.automation import Automation
from app.db.models.billing_plan import BillingPlan
from app.db.models.broadcast import Broadcast
from app.db.models.business_profile import BusinessProfile
from app.db.models.consent_event import ConsentEvent
from app.db.models.contact import Contact
from app.db.models.content_asset import ContentAsset
from app.db.models.conversation import Conversation
from app.db.models.kb_chunk import KBChunk
from app.db.models.lead_assignment import LeadAssignment
from app.db.models.message import Message
from app.db.models.number import Number
from app.db.models.org_page import OrgPage
from app.db.models.outcome_event import OutcomeEvent
from app.db.models.playbook import Playbook, PlaybookRun
from app.db.models.product import Product
from app.db.models.protection_event import ProtectionEvent
from app.db.models.quality_event import QualityEvent
from app.db.models.sales_inquiry import SalesInquiry
from app.db.models.sequence import Sequence, SequenceEnrollment
from app.db.models.team_member import TeamMember
from app.db.models.template import Template

__all__ = [
    "Automation",
    "BillingPlan",
    "Broadcast",
    "BusinessProfile",
    "ConsentEvent",
    "Contact",
    "ContentAsset",
    "Conversation",
    "KBChunk",
    "LeadAssignment",
    "Message",
    "Number",
    "OrgPage",
    "OutcomeEvent",
    "Playbook",
    "PlaybookRun",
    "Product",
    "ProtectionEvent",
    "QualityEvent",
    "SalesInquiry",
    "Sequence",
    "SequenceEnrollment",
    "TeamMember",
    "Template",
]
