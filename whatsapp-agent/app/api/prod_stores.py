"""DB-backed twins of the in-memory auxiliary stores (production mode).

Selected by ``REPO_BACKEND=db`` alongside DbOperatorRepository so EVERY console
surface — Triggers, Team, AI Config profile, Tools, Buy-intent tuning, the RAG
knowledge base — survives a restart. Each class mirrors the exact surface the
routes already use, so nothing above this layer changes.
"""

from __future__ import annotations

import uuid
from collections.abc import MutableMapping
from typing import Any

from sqlalchemy import select

from app.automation.engine import Automation as AutomationRule
from app.db.models.automation import Automation as AutomationRow
from app.db.models.business_profile import BusinessProfile
from app.db.models.team_member import TeamMember
from app.db.session import session_scope
from app.team.store import Member

# Keys of the business profile that live in typed columns; everything else the
# console writes (role_mode, sector, cta, qualification_questions, …) goes into
# the attributes JSONB unchanged.
_PROFILE_COLUMNS = ("name", "details", "policies", "hours", "locations")
# attributes keys reserved for other stores that piggyback on the profile row.
_RESERVED_ATTR_KEYS = ("_tools_config", "_buy_intent")


class DbBusinessProfiles(MutableMapping):
    """dict-like ``org_id -> profile`` over the business_profiles table.

    Routes treat profiles as a plain mapping (``profiles.get(org, {})`` /
    ``profiles[org] = merged``) — this preserves that contract.
    """

    def _row(self, s, org_id: str) -> BusinessProfile | None:
        return s.scalars(select(BusinessProfile)
                         .where(BusinessProfile.org_id == org_id)).first()

    @staticmethod
    def _to_dict(row: BusinessProfile) -> dict:
        out = {"name": row.name, "details": row.details, "policies": row.policies,
               "hours": row.hours or {}, "locations": row.locations or []}
        for k, v in (row.attributes or {}).items():
            if k not in _RESERVED_ATTR_KEYS:
                out[k] = v
        return {k: v for k, v in out.items() if v is not None}

    def __getitem__(self, org_id: str) -> dict:
        with session_scope() as s:
            row = self._row(s, org_id)
            if row is None:
                raise KeyError(org_id)
            return self._to_dict(row)

    def __setitem__(self, org_id: str, profile: dict) -> None:
        with session_scope() as s:
            row = self._row(s, org_id)
            if row is None:
                row = BusinessProfile(org_id=org_id, name=profile.get("name") or org_id)
                s.add(row)
            attrs = {k: v for k, v in (row.attributes or {}).items()
                     if k in _RESERVED_ATTR_KEYS}
            for key, value in profile.items():
                if key in _PROFILE_COLUMNS:
                    setattr(row, key, value)
                else:
                    attrs[key] = value
            row.attributes = attrs

    def __delitem__(self, org_id: str) -> None:
        with session_scope() as s:
            row = self._row(s, org_id)
            if row is None:
                raise KeyError(org_id)
            s.delete(row)

    def __iter__(self):
        with session_scope() as s:
            return iter([r.org_id for r in s.scalars(select(BusinessProfile))])

    def __len__(self) -> int:
        with session_scope() as s:
            return len(s.scalars(select(BusinessProfile)).all())

    # -- reserved-attribute helpers (tools config, buy-intent tuning) --------

    def get_reserved(self, org_id: str, key: str, default: Any = None) -> Any:
        with session_scope() as s:
            row = self._row(s, org_id)
            if row is None:
                return default
            return (row.attributes or {}).get(key, default)

    def set_reserved(self, org_id: str, key: str, value: Any) -> None:
        with session_scope() as s:
            row = self._row(s, org_id)
            if row is None:
                row = BusinessProfile(org_id=org_id, name=org_id)
                s.add(row)
                s.flush()
            attrs = dict(row.attributes or {})
            attrs[key] = value
            row.attributes = attrs

    def reserved_by_org(self, key: str) -> dict[str, Any]:
        with session_scope() as s:
            out = {}
            for row in s.scalars(select(BusinessProfile)):
                if key in (row.attributes or {}):
                    out[row.org_id] = row.attributes[key]
            return out


class DbToolsConfig(MutableMapping):
    """Per-org Neural-Engine tool config, stored on the org's profile row."""

    def __init__(self, profiles: DbBusinessProfiles) -> None:
        self._profiles = profiles

    def __getitem__(self, org_id: str) -> dict:
        value = self._profiles.get_reserved(org_id, "_tools_config")
        if value is None:
            raise KeyError(org_id)
        return value

    def __setitem__(self, org_id: str, value: dict) -> None:
        self._profiles.set_reserved(org_id, "_tools_config", value)

    def __delitem__(self, org_id: str) -> None:
        self._profiles.set_reserved(org_id, "_tools_config", None)

    def __iter__(self):
        return iter(self._profiles.reserved_by_org("_tools_config"))

    def __len__(self) -> int:
        return len(self._profiles.reserved_by_org("_tools_config"))

    def setdefault(self, org_id: str, default=None):
        try:
            return self[org_id]
        except KeyError:
            self[org_id] = default
            return default


_PACK_ID_NS = uuid.UUID("6ba7b812-9dad-11d1-80b4-00c04fd430c8")  # uuid5 namespace


def _rule_uuid(value) -> uuid.UUID | None:
    """Automation ids arrive either as UUIDs (DB-created) or as deterministic
    slugs from scenario packs ("pack-org-hospital-0"). Deriving a uuid5 from the
    slug keeps apply_pack's idempotency working against the UUID primary key."""
    if not value:
        return None
    parsed = _uuid(value)
    return parsed if parsed is not None else uuid.uuid5(_PACK_ID_NS, str(value))


class DbAutomationStore:
    """Smart-Trigger rules over the automations table (same surface as InMemory)."""

    @staticmethod
    def _to_rule(row: AutomationRow) -> AutomationRule:
        return AutomationRule(id=str(row.id), org_id=row.org_id, name=row.name,
                              when=row.when_event, then=row.then_action,
                              params=row.params or {}, enabled=row.enabled,
                              match=row.match_conditions or {})

    def list(self, org_id: str) -> list[AutomationRule]:
        with session_scope() as s:
            rows = s.scalars(select(AutomationRow)
                             .where(AutomationRow.org_id == org_id)
                             .order_by(AutomationRow.created_at)).all()
            return [self._to_rule(r) for r in rows]

    def get(self, automation_id: str) -> AutomationRule | None:
        rid = _rule_uuid(automation_id)
        if rid is None:
            return None
        with session_scope() as s:
            row = s.get(AutomationRow, rid)
            return self._to_rule(row) if row else None

    def add(self, automation: AutomationRule) -> AutomationRule:
        with session_scope() as s:
            row = AutomationRow(org_id=automation.org_id, name=automation.name,
                                when_event=automation.when, then_action=automation.then,
                                params=automation.params or {}, enabled=automation.enabled,
                                match_conditions=automation.match or {})
            derived = _rule_uuid(automation.id)
            if derived is not None:
                row.id = derived
            s.add(row)
            s.flush()
            return self._to_rule(row)

    def toggle(self, automation_id: str, enabled: bool) -> AutomationRule | None:
        rid = _rule_uuid(automation_id)
        if rid is None:
            return None
        with session_scope() as s:
            row = s.get(AutomationRow, rid)
            if row is None:
                return None
            row.enabled = enabled
            s.flush()
            return self._to_rule(row)

    def delete(self, automation_id: str) -> bool:
        rid = _rule_uuid(automation_id)
        if rid is None:
            return False
        with session_scope() as s:
            row = s.get(AutomationRow, rid)
            if row is None:
                return False
            s.delete(row)
            return True


class DbTeamStore:
    """TeamStore protocol over team_members (roles, availability, credentials)."""

    @staticmethod
    def _to_member(row: TeamMember) -> Member:
        attrs = row.attributes or {}
        return Member(id=str(row.id), org_id=row.org_id, username=row.username or "",
                      role=row.role, name=row.name, password_hash=row.password_hash or "",
                      email=row.email, vertical=row.vertical,
                      skills=list(row.skills or []),
                      working_hours=dict(row.working_hours or {}),
                      timezone=row.timezone, weight=row.weight or 1,
                      max_open_leads=row.max_open_leads or 0,
                      is_available=row.is_available, is_active=row.is_active,
                      **({} if not attrs else {}))

    def list(self, org_id: str) -> list[Member]:
        with session_scope() as s:
            rows = s.scalars(select(TeamMember).where(TeamMember.org_id == org_id)
                             .order_by(TeamMember.created_at)).all()
            return [self._to_member(r) for r in rows]

    def get(self, member_id: str) -> Member | None:
        mid = _uuid(member_id)
        if mid is None:
            return None
        with session_scope() as s:
            row = s.get(TeamMember, mid)
            return self._to_member(row) if row else None

    def get_by_username(self, username: str) -> Member | None:
        with session_scope() as s:
            row = s.scalars(select(TeamMember)
                            .where(TeamMember.username == username)).first()
            return self._to_member(row) if row else None

    def add(self, member: Member) -> Member:
        with session_scope() as s:
            row = TeamMember(org_id=member.org_id, name=member.name, email=member.email,
                             vertical=member.vertical, role=member.role,
                             username=member.username or None,
                             password_hash=member.password_hash or None,
                             skills=member.skills or [],
                             working_hours=member.working_hours or {},
                             timezone=member.timezone, weight=member.weight,
                             max_open_leads=member.max_open_leads,
                             is_available=member.is_available, is_active=member.is_active)
            s.add(row)
            s.flush()
            return self._to_member(row)

    def update(self, member_id: str, **fields) -> Member | None:
        mid = _uuid(member_id)
        if mid is None:
            return None
        with session_scope() as s:
            row = s.get(TeamMember, mid)
            if row is None:
                return None
            for key, value in fields.items():
                if hasattr(row, key):
                    setattr(row, key, value)
            s.flush()
            return self._to_member(row)

    def delete(self, member_id: str) -> bool:
        mid = _uuid(member_id)
        if mid is None:
            return False
        with session_scope() as s:
            row = s.get(TeamMember, mid)
            if row is None:
                return False
            s.delete(row)
            return True


class PgKnowledge:
    """(add + search) knowledge store over kb_chunk / pgvector.

    The column is VECTOR(1024); Gemini embeddings arrive larger (MRL-trained,
    so truncation is supported by design) — ``fit_embedding`` truncates and
    L2-normalizes on both write and query so cosine distances stay valid.
    Kept in sync with ``DbKnowledgeWriter`` (the actual ingestion write path)
    by sharing that one helper rather than duplicating the dimension logic.
    """

    def add(self, *, org_id: str, content: str, embedding: list[float],
            title: str | None = None, source: str | None = None,
            source_uri: str | None = None, chunk_index: int | None = None,
            language: str | None = None, metadata: dict | None = None,
            vertical: str = "general") -> None:
        from app.db.models.kb_chunk import KBChunk, fit_embedding

        with session_scope() as s:
            s.add(KBChunk(org_id=org_id, vertical=vertical, content=content,
                          embedding=fit_embedding(embedding),
                          title=title, source=source, source_uri=source_uri,
                          chunk_index=chunk_index, language=language,
                          attributes=metadata or {}))

    async def search(self, *, org_id: str, embedding: list[float], top_k: int,
                     filters: dict) -> list:
        from app.db.models.kb_chunk import fit_embedding
        from app.rag.fetch import PgVectorKnowledgeStore

        with session_scope() as s:
            inner = PgVectorKnowledgeStore(s)
            return await inner.search(org_id=org_id, embedding=fit_embedding(embedding),
                                      top_k=top_k, filters=filters or {})


def _uuid(value) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def hydrate_buy_intent(profiles: DbBusinessProfiles) -> None:
    """Load persisted buy-intent tuning (threshold + hot terms) into the scorer
    at startup, and mirror future changes back to the profile row so tuning
    survives restarts like everything else."""
    from app.sales import buy_intent

    stored = profiles.reserved_by_org("_buy_intent")
    for org_id, cfg in stored.items():
        if isinstance(cfg.get("threshold"), (int, float)):
            buy_intent.set_org_threshold(org_id, float(cfg["threshold"]))
        if isinstance(cfg.get("hot_terms"), list):
            buy_intent.set_org_hot_terms(org_id, cfg["hot_terms"])

    def persist(org_id: str, change: dict) -> None:
        cfg = profiles.get_reserved(org_id, "_buy_intent", {}) or {}
        cfg.update(change)
        profiles.set_reserved(org_id, "_buy_intent", cfg)

    buy_intent.set_persist_hook(persist)
