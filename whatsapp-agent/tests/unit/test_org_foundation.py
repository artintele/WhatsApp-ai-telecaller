"""Stage 0A: org_id first-class on contacts/conversations + page->org resolver + session."""

from __future__ import annotations

import uuid

from app.db import session as db_session
from app.db.models.contact import Contact
from app.db.models.conversation import Conversation
from app.integrations.meta_leads import make_org_resolver, parse_page_org_map


def test_contact_and_conversation_have_org_id():
    c = Contact(id=uuid.uuid4(), org_id="org-a", wa_id="919812345670", vertical="education")
    assert c.org_id == "org-a"
    conv = Conversation(id=uuid.uuid4(), org_id="org-a", contact_id=c.id, vertical="education", state="open")
    assert conv.org_id == "org-a"
    # org_id is indexed on both tables.
    assert "ix_contacts_org_id" in {ix.name for ix in Contact.__table__.indexes}
    assert "ix_conversations_org_id" in {ix.name for ix in Conversation.__table__.indexes}


def test_page_org_map_resolution():
    page_map = parse_page_org_map("PAGE-1:org-a, PAGE-2:org-b")
    assert page_map == {"PAGE-1": "org-a", "PAGE-2": "org-b"}
    resolve = make_org_resolver(page_map=page_map, default_org="org-demo")
    assert resolve("PAGE-1") == "org-a"
    assert resolve("PAGE-2") == "org-b"
    assert resolve("UNKNOWN") == "org-demo"   # fallback tenant
    assert resolve(None) == "org-demo"


def test_session_factory_surface():
    # Importable + lazy (no connection on import); the expected API exists.
    assert hasattr(db_session, "get_session")
    assert hasattr(db_session, "session_scope")
    assert callable(db_session.session_factory)
