"""Database tables. Entities and rules: docs/DATA_MODEL.md.

Two groups:
- Identity tables (users, sessions, login_attempts) are read before the organization is known, at
  sign-in. They hold no customer data and have no row-level security.
- Everything else belongs to an organization and is protected by row-level security (app/db/rls.py).
"""

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgRow, Timestamps, enum_column, org_fk
from app.security.crypto import EncryptedString

# ---------- enums ----------


class Language(enum.StrEnum):
    he = "he"
    en = "en"


class PartyKind(enum.StrEnum):
    individual = "individual"
    company = "company"


class Channel(enum.StrEnum):
    whatsapp = "whatsapp"
    email = "email"
    phone = "phone"


class CustomerStatus(enum.StrEnum):
    active = "active"
    inactive = "inactive"


class PropertyKind(enum.StrEnum):
    complex = "complex"
    building = "building"
    apartment = "apartment"
    office = "office"
    shop = "shop"
    commercial = "commercial"
    parking = "parking"
    storage = "storage"
    other = "other"


class Role(enum.StrEnum):
    managing_director = "managing_director"
    property_manager = "property_manager"
    operations = "operations"
    finance = "finance"
    accountant = "accountant"


class IssueCategory(enum.StrEnum):
    """What kind of problem; also the trades a professional handles."""

    plumbing = "plumbing"
    electrical = "electrical"
    hvac = "hvac"
    structural = "structural"
    appliances = "appliances"
    pests = "pests"
    locks = "locks"
    elevator = "elevator"
    cleaning = "cleaning"
    other = "other"


class Urgency(enum.StrEnum):
    low = "low"
    normal = "normal"
    high = "high"
    emergency = "emergency"


class IssueStatus(enum.StrEnum):
    """Spec §7, in order. Open = not closed or cancelled."""

    new = "new"
    under_review = "under_review"
    awaiting_quote = "awaiting_quote"
    awaiting_approval = "awaiting_approval"
    approved = "approved"
    scheduled = "scheduled"
    in_progress = "in_progress"
    awaiting_signoff = "awaiting_signoff"
    closed = "closed"
    cancelled = "cancelled"


class ActorType(enum.StrEnum):
    """Who reported an issue or did something on it."""

    customer = "customer"
    tenant = "tenant"
    user = "user"


class IssueEventKind(enum.StrEnum):
    status = "status"
    note = "note"
    attachment = "attachment"
    assignment = "assignment"
    professional = "professional"


class FormContext(enum.StrEnum):
    """The record a form is generated from; decides which {{fields}} it may use (app/core/templates.py)."""

    lease = "lease"
    property = "property"
    customer = "customer"
    tenant = "tenant"
    issue = "issue"
    payment_request = "payment_request"
    agreement = "agreement"


class TemplateKind(enum.StrEnum):
    document = "document"  # printable
    message = "message"  # the text of a WhatsApp or email message


class FeeModel(enum.StrEnum):
    fixed = "fixed"
    percent_of_rent = "percent_of_rent"
    percent_with_minimum = "percent_with_minimum"  # the percentage or the monthly minimum, whichever is higher


class BillingFrequency(enum.StrEnum):
    monthly = "monthly"
    quarterly = "quarterly"


class AgreementSource(enum.StrEnum):
    generated = "generated"  # created here from the customer's details
    imported = "imported"  # read from an existing document


# ---------- organizations and identity ----------


class Organization(Timestamps, Base):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    default_language: Mapped[Language] = mapped_column(enum_column(Language), default=Language.he)
    currency: Mapped[str] = mapped_column(String(3), default="ILS")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Jerusalem")
    # The company's own details, printed on documents and messages ({{company.*}}), and ignored when
    # reading an owner's details from an agreement.
    tax_id: Mapped[str | None] = mapped_column(String(20))  # the company number, printed on every document
    representative: Mapped[str | None] = mapped_column(String(200))  # signs documents, appointed in powers of attorney
    phone: Mapped[str | None] = mapped_column(String(20))  # E.164
    email: Mapped[str | None] = mapped_column(String(320))
    address: Mapped[str | None] = mapped_column(String(300))
    bank_details: Mapped[str | None] = mapped_column(EncryptedString(500))  # financial: encrypted at rest


class User(Timestamps, Base):
    """A person who signs in. Which organization they work in, and as what, is a Membership."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)  # lower-case
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    totp_secret: Mapped[str | None] = mapped_column(EncryptedString(255))
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # The last 30-second step a code was accepted for: the same code cannot be used twice.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Membership(OrgRow, Base):
    __tablename__ = "memberships"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[Role] = mapped_column(enum_column(Role))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (UniqueConstraint("organization_id", "user_id"),)


class AuthSession(Base):
    """A signed-in browser. The cookie holds a random token; only its hash is stored here."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    # False until the one-time code was checked; such a session can only set up 2FA.
    mfa_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Base):
    """Failed sign-ins, for rate limiting. `key` is a keyed fingerprint of the email or the address — never the value."""

    __tablename__ = "login_attempts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_login_attempts_key_at", "key", "at"),)


# ---------- cross-cutting ----------


class Counter(Base):
    """The next human number per organization (customer #12, issue #1042)."""

    __tablename__ = "counters"

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[int] = mapped_column(Integer)


class AuditEvent(Base):
    """Append-only: the API's database role may insert and read, never change or delete (spec §8)."""

    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64))  # e.g. "customer.create", "customer.reveal_tax_id"
    entity_type: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID | None] = mapped_column()
    # Field names and non-personal values only — never a name, ID number, phone or free text.
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


# ---------- customers, properties, tenants ----------


class Customer(OrgRow, Base):
    __tablename__ = "customers"

    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[PartyKind] = mapped_column(enum_column(PartyKind))
    name: Mapped[str] = mapped_column(String(200))
    tax_id: Mapped[str | None] = mapped_column(EncryptedString(255))  # identifier: encrypted at rest
    tax_id_index: Mapped[str | None] = mapped_column(String(64))  # fingerprint of the digits, for duplicates
    phone: Mapped[str] = mapped_column(String(20))  # E.164
    email: Mapped[str | None] = mapped_column(String(320))  # lower-case
    billing_address: Mapped[str | None] = mapped_column(String(300))
    preferred_language: Mapped[Language] = mapped_column(enum_column(Language), default=Language.he)
    preferred_channel: Mapped[Channel] = mapped_column(enum_column(Channel), default=Channel.whatsapp)
    status: Mapped[CustomerStatus] = mapped_column(enum_column(CustomerStatus), default=CustomerStatus.active)
    notes: Mapped[str | None] = mapped_column(Text)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (UniqueConstraint("organization_id", "number"), Index("ix_customers_tax_id_index", "organization_id", "tax_id_index"))


class Property(OrgRow, Base):
    __tablename__ = "properties"

    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[PropertyKind] = mapped_column(enum_column(PropertyKind))
    parent_id: Mapped[uuid.UUID | None] = mapped_column()  # the property this one is part of
    address: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    unit: Mapped[str | None] = mapped_column(String(20))
    floor: Mapped[int | None] = mapped_column(Integer)
    area_sqm: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    rooms: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    block: Mapped[str | None] = mapped_column(String(20))  # גוש
    parcel: Mapped[str | None] = mapped_column(String(20))  # חלקה
    notes: Mapped[str | None] = mapped_column(Text)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            UniqueConstraint("organization_id", "number"),
            org_fk("parent_id", "properties"),
            CheckConstraint("parent_id <> id", name="not_own_parent"),
            Index("ix_properties_parent_id", "parent_id"),
        )


class Ownership(OrgRow, Base):
    __tablename__ = "ownerships"

    customer_id: Mapped[uuid.UUID] = mapped_column(index=True)
    property_id: Mapped[uuid.UUID] = mapped_column(index=True)
    share_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(100))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)  # empty = current

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("customer_id", "customers"),
            org_fk("property_id", "properties"),
            CheckConstraint("share_percent > 0 AND share_percent <= 100", name="share_range"),
            CheckConstraint("end_date IS NULL OR end_date >= start_date", name="dates_in_order"),
        )


class Tenant(OrgRow, Base):
    __tablename__ = "tenants"

    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[PartyKind] = mapped_column(enum_column(PartyKind))
    name: Mapped[str] = mapped_column(String(200))
    tax_id: Mapped[str | None] = mapped_column(EncryptedString(255))
    tax_id_index: Mapped[str | None] = mapped_column(String(64))
    phone: Mapped[str] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(320))
    preferred_language: Mapped[Language] = mapped_column(enum_column(Language), default=Language.he)
    notes: Mapped[str | None] = mapped_column(Text)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (UniqueConstraint("organization_id", "number"),)


class Lease(OrgRow, Base):
    __tablename__ = "leases"

    property_id: Mapped[uuid.UUID] = mapped_column(index=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    monthly_rent_minor: Mapped[int] = mapped_column(BigInteger)  # agorot, never a float
    currency: Mapped[str] = mapped_column(String(3), default="ILS")

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("property_id", "properties"),
            org_fk("tenant_id", "tenants"),
            CheckConstraint("end_date >= start_date", name="dates_in_order"),
            CheckConstraint("monthly_rent_minor >= 0", name="rent_not_negative"),
        )


# ---------- professionals and issues ----------

TRADES_SQL = ", ".join(f"'{c.value}'" for c in IssueCategory)


class ServiceArea(OrgRow, Base):
    """A region the organization works in, made of cities. Editing it changes every professional who serves it."""

    __tablename__ = "service_areas"

    name: Mapped[str] = mapped_column(String(100))
    cities: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (UniqueConstraint("organization_id", "name"),)


class Professional(OrgRow, Base):
    """A plumber, electrician, contractor … who does work on issues (the spec's "vendor"). Never signs in."""

    __tablename__ = "professionals"

    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[PartyKind] = mapped_column(enum_column(PartyKind))
    name: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[str | None] = mapped_column(String(200))
    tax_id: Mapped[str | None] = mapped_column(EncryptedString(255))
    tax_id_index: Mapped[str | None] = mapped_column(String(64))
    phone: Mapped[str] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(320))
    trades: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)  # issue categories they handle
    extra_cities: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list)  # served outside their regions
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str | None] = mapped_column(Text)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            UniqueConstraint("organization_id", "number"),
            CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
            CheckConstraint(f"trades <@ ARRAY[{TRADES_SQL}]::varchar[]", name="known_trades"),
        )


class ProfessionalServiceArea(OrgRow, Base):
    """Which regions a professional serves."""

    __tablename__ = "professional_service_areas"

    professional_id: Mapped[uuid.UUID] = mapped_column(index=True)
    service_area_id: Mapped[uuid.UUID] = mapped_column(index=True)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("professional_id", "professionals", "fk_professional_service_areas_professional"),
            org_fk("service_area_id", "service_areas", "fk_professional_service_areas_service_area"),
            UniqueConstraint("professional_id", "service_area_id"),
        )


class Issue(OrgRow, Base):
    """A service request about a property (spec §7)."""

    __tablename__ = "issues"

    number: Mapped[int] = mapped_column(Integer)
    property_id: Mapped[uuid.UUID] = mapped_column(index=True)
    # The managing customer when the issue was opened: a later sale does not move old issues.
    customer_id: Mapped[uuid.UUID] = mapped_column(index=True)
    reporter_type: Mapped[ActorType] = mapped_column(enum_column(ActorType, "reporter_type"))
    reporter_id: Mapped[uuid.UUID] = mapped_column()  # a customer, tenant or user, by reporter_type
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # the employee responsible
    professional_id: Mapped[uuid.UUID | None] = mapped_column(index=True)  # who does the work
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[IssueCategory] = mapped_column(enum_column(IssueCategory))
    location: Mapped[str | None] = mapped_column(String(200))  # where in the property
    urgency: Mapped[Urgency] = mapped_column(enum_column(Urgency))
    status: Mapped[IssueStatus] = mapped_column(enum_column(IssueStatus), default=IssueStatus.new)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column(Text)
    actual_cost_minor: Mapped[int | None] = mapped_column(BigInteger)  # agorot; 0 = "no cost"

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            UniqueConstraint("organization_id", "number"),
            org_fk("property_id", "properties"),
            org_fk("customer_id", "customers"),
            org_fk("professional_id", "professionals"),
            CheckConstraint("actual_cost_minor >= 0", name="cost_not_negative"),
            # Spec §7: closing needs a resolution, a completion time and the actual cost (0 = no cost).
            CheckConstraint(
                "status <> 'closed' OR (closed_at IS NOT NULL AND resolution IS NOT NULL AND actual_cost_minor IS NOT NULL)",
                name="closed_complete",
            ),
            CheckConstraint("(closed_at IS NULL) = (status NOT IN ('closed', 'cancelled'))", name="closed_at_when_done"),
        )


class IssueEvent(OrgRow, Base):
    """Append-only history of an issue: the API may add and read, never change or delete."""

    __tablename__ = "issue_events"

    issue_id: Mapped[uuid.UUID] = mapped_column(index=True)
    kind: Mapped[IssueEventKind] = mapped_column(enum_column(IssueEventKind))
    actor_type: Mapped[ActorType] = mapped_column(enum_column(ActorType, "actor_type"))
    actor_id: Mapped[uuid.UUID] = mapped_column()
    from_status: Mapped[IssueStatus | None] = mapped_column(enum_column(IssueStatus, "from_status"))
    to_status: Mapped[IssueStatus | None] = mapped_column(enum_column(IssueStatus, "to_status"))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # assignment events; empty = unassigned
    professional_id: Mapped[uuid.UUID | None] = mapped_column()  # professional events; empty = removed
    body: Mapped[str | None] = mapped_column(Text)
    internal: Mapped[bool] = mapped_column(Boolean, default=True)  # internal notes are never shown to tenants
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("issue_id", "issues"),
            org_fk("professional_id", "professionals"),
        )


# ---------- form templates and management agreements ----------


class FormTemplate(OrgRow, Base):
    """A printable document or a message, as text with {{placeholders}} per language (app/core/templates.py)."""

    __tablename__ = "form_templates"

    name: Mapped[str] = mapped_column(String(200))
    context: Mapped[FormContext] = mapped_column(enum_column(FormContext))
    kind: Mapped[TemplateKind] = mapped_column(enum_column(TemplateKind))
    body: Mapped[dict[str, str]] = mapped_column(JSONB)  # {"he": "...", "en": "..."}: at least one language
    # The agreement document itself: states every detail of the record and imports back (AGREEMENT_REQUIRED).
    importable: Mapped[bool] = mapped_column(Boolean, default=False)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            CheckConstraint("body <> '{}'::jsonb", name="body_not_empty"),
            CheckConstraint("NOT importable OR context = 'agreement'", name="importable_agreement_only"),
        )


class ManagementAgreement(OrgRow, Base):
    """The contract between the company and an owner (spec §2). Status is derived: see app/core/agreements.py."""

    __tablename__ = "management_agreements"

    number: Mapped[int] = mapped_column(Integer)
    customer_id: Mapped[uuid.UUID] = mapped_column(index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)  # empty: until either side ends it
    fee_model: Mapped[FeeModel] = mapped_column(enum_column(FeeModel))
    fee_minor: Mapped[int | None] = mapped_column(BigInteger)  # the monthly amount, or the monthly minimum
    fee_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))  # percentage of the rent
    plus_vat: Mapped[bool] = mapped_column(Boolean, default=False)  # the fee is before VAT
    billing_frequency: Mapped[BillingFrequency] = mapped_column(enum_column(BillingFrequency), default=BillingFrequency.monthly)
    approval_threshold_minor: Mapped[int | None] = mapped_column(BigInteger)  # owner consent above this cost (spec §7)
    language: Mapped[Language] = mapped_column(enum_column(Language))
    source: Mapped[AgreementSource] = mapped_column(enum_column(AgreementSource))
    # The imported document's name. The file itself goes to private file storage (later), never into the database.
    file_name: Mapped[str | None] = mapped_column(String(255))
    signed_at: Mapped[date | None] = mapped_column(Date)  # empty while it is a draft

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            UniqueConstraint("organization_id", "number"),
            org_fk("customer_id", "customers"),
            CheckConstraint("end_date IS NULL OR end_date > start_date", name="dates_in_order"),
            # Only the fee of the chosen model is kept (as in the screens' addAgreement).
            CheckConstraint(
                "(fee_model = 'fixed' AND fee_minor IS NOT NULL AND fee_percent IS NULL)"
                " OR (fee_model = 'percent_of_rent' AND fee_percent IS NOT NULL AND fee_minor IS NULL)"
                " OR (fee_model = 'percent_with_minimum' AND fee_percent IS NOT NULL AND fee_minor IS NOT NULL)",
                name="fee_matches_model",
            ),
            CheckConstraint("fee_percent > 0 AND fee_percent <= 100", name="fee_percent_range"),
            CheckConstraint("fee_minor >= 0", name="fee_not_negative"),
            CheckConstraint("approval_threshold_minor >= 0", name="threshold_not_negative"),
        )


class AgreementProperty(OrgRow, Base):
    """The properties an agreement covers, in the document's order: the first is the main property."""

    __tablename__ = "agreement_properties"

    agreement_id: Mapped[uuid.UUID] = mapped_column(index=True)
    property_id: Mapped[uuid.UUID] = mapped_column(index=True)
    position: Mapped[int] = mapped_column(SmallInteger)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("agreement_id", "management_agreements", "fk_agreement_properties_agreement"),
            org_fk("property_id", "properties", "fk_agreement_properties_property"),
            UniqueConstraint("agreement_id", "property_id"),
            UniqueConstraint("agreement_id", "position"),
        )
