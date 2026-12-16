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


class RequestState(enum.StrEnum):
    """What is stored on a payment request. "partially_paid" and "paid" are derived from verified payments
    (app/core/collections.py), so a payment and the request's status can never disagree."""

    scheduled = "scheduled"  # not sent yet
    sent = "sent"
    paused = "paused"  # a dispute: reminders stop until resumed (spec §5)
    cancelled = "cancelled"


class ReminderAnchor(enum.StrEnum):
    issue_date = "issue_date"  # issue_date + 0 is the payment request itself
    due_date = "due_date"


class RuleChannel(enum.StrEnum):
    preferred = "preferred"  # the customer's preferred channel
    whatsapp = "whatsapp"
    email = "email"


class MessageChannel(enum.StrEnum):
    whatsapp = "whatsapp"
    email = "email"


class MessageStatus(enum.StrEnum):
    # WhatsApp is not integrated: a WhatsApp message is "ready" until the user sends it by hand from a
    # pre-filled chat. An email is "queued" in the same transaction and sent right after (outbox).
    ready = "ready"
    queued = "queued"
    sent = "sent"
    delivered = "delivered"
    failed = "failed"
    # Prepared but never sent: the request was paid, paused or cancelled, or a newer message replaced it.
    withdrawn = "withdrawn"


class PaymentStatus(enum.StrEnum):
    pending = "pending"  # recorded, waiting for verification: does not count yet (spec §5)
    verified = "verified"
    rejected = "rejected"


class PaymentMethod(enum.StrEnum):
    bank_transfer = "bank_transfer"
    other = "other"


class VatMode(enum.StrEnum):
    """How the company's amounts relate to VAT (a company setting, confirmed with the accountant)."""

    before_vat = "before_vat"  # amounts are before VAT; VAT is added (a licensed dealer, "plus VAT")
    including_vat = "including_vat"  # amounts already include VAT (a licensed dealer)
    exempt = "exempt"  # an exempt dealer: no VAT, receipts only


class InvoicingEnvironment(enum.StrEnum):
    sandbox = "sandbox"
    production = "production"


class DocumentStatus(enum.StrEnum):
    pending = "pending"  # being issued, or the outcome is unknown: checked with the provider before any retry
    issued = "issued"
    failed = "failed"  # the provider refused it, or could not be reached; retried by a person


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
    vat_mode: Mapped[VatMode] = mapped_column(enum_column(VatMode), default=VatMode.before_vat)
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("18.00"))  # percent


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
    invoicing_client_id: Mapped[str | None] = mapped_column(String(64))  # the same customer in Green Invoice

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


# ---------- payment requests, payments and messages (spec §5) ----------


class ReminderRule(OrgRow, Base):
    """One step of the reminder schedule: days relative to the issue or due date (-3 = three days before)."""

    __tablename__ = "reminder_rules"

    anchor: Mapped[ReminderAnchor] = mapped_column(enum_column(ReminderAnchor))
    offset_days: Mapped[int] = mapped_column(SmallInteger)
    channel: Mapped[RuleChannel] = mapped_column(enum_column(RuleChannel))
    template_id: Mapped[uuid.UUID] = mapped_column()
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("template_id", "form_templates"),
            CheckConstraint("offset_days BETWEEN -60 AND 120", name="offset_range"),
        )


class PaymentRequest(OrgRow, Base):
    """A demand for payment sent to a customer. Amounts are fixed once created: a wrong request is
    cancelled and a new one made (financial records are corrected by new entries, spec §5)."""

    __tablename__ = "payment_requests"

    number: Mapped[int] = mapped_column(Integer)
    customer_id: Mapped[uuid.UUID] = mapped_column(index=True)
    property_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    description: Mapped[str] = mapped_column(String(300))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="ILS")
    issue_date: Mapped[date] = mapped_column(Date)  # when it is sent
    due_date: Mapped[date] = mapped_column(Date)
    state: Mapped[RequestState] = mapped_column(enum_column(RequestState), default=RequestState.scheduled)
    paused_reason: Mapped[str | None] = mapped_column(String(300))
    review_date: Mapped[date | None] = mapped_column(Date)  # when a paused request is looked at again
    cancelled_reason: Mapped[str | None] = mapped_column(String(300))

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            UniqueConstraint("organization_id", "number"),
            org_fk("customer_id", "customers"),
            org_fk("property_id", "properties"),
            CheckConstraint("amount_minor > 0", name="amount_positive"),
            CheckConstraint("due_date >= issue_date", name="dates_in_order"),
            CheckConstraint("state <> 'paused' OR paused_reason IS NOT NULL", name="paused_with_reason"),
        )


class Payment(OrgRow, Base):
    """Money received against a request, recorded by an employee and counted only once verified.

    The API may add rows and change only the verification columns (column-level grant in the migration):
    the amount, date and request of a payment never change. A mistake is rejected, and recorded again.
    """

    __tablename__ = "payments"

    payment_request_id: Mapped[uuid.UUID] = mapped_column(index=True)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    paid_on: Mapped[date] = mapped_column(Date)
    method: Mapped[PaymentMethod] = mapped_column(enum_column(PaymentMethod))
    note: Mapped[str | None] = mapped_column(String(300))
    recorded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[PaymentStatus] = mapped_column(enum_column(PaymentStatus), default=PaymentStatus.pending)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_reason: Mapped[str | None] = mapped_column(String(300))

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("payment_request_id", "payment_requests"),
            CheckConstraint("amount_minor > 0", name="amount_positive"),
            CheckConstraint("(status = 'pending') = (decided_at IS NULL)", name="decided_when_done"),
            CheckConstraint("status <> 'rejected' OR rejected_reason IS NOT NULL", name="rejected_with_reason"),
        )


class OutgoingMessage(OrgRow, Base):
    """A payment request or reminder as sent: the text is kept exactly as it went out (spec §5, §8).

    The API may add rows and change only the delivery columns. One message per rule and request makes
    the reminder job idempotent; messages sent by hand have no rule.
    """

    __tablename__ = "outgoing_messages"

    payment_request_id: Mapped[uuid.UUID] = mapped_column(index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(index=True)
    rule_id: Mapped[uuid.UUID | None] = mapped_column()
    template_id: Mapped[uuid.UUID | None] = mapped_column()
    channel: Mapped[MessageChannel] = mapped_column(enum_column(MessageChannel))
    to: Mapped[str] = mapped_column(String(320))  # the phone (E.164) or email it went to
    subject: Mapped[str | None] = mapped_column(String(200))  # email only
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[MessageStatus] = mapped_column(enum_column(MessageStatus))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # empty: the reminder job
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0)
    error: Mapped[str | None] = mapped_column(String(64))  # a code, never the provider's text (it may quote the address)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("payment_request_id", "payment_requests", "fk_outgoing_messages_payment_request"),
            org_fk("customer_id", "customers"),
            org_fk("rule_id", "reminder_rules"),
            org_fk("template_id", "form_templates"),
            UniqueConstraint("payment_request_id", "rule_id"),
            Index("ix_outgoing_messages_status", "organization_id", "status"),
        )


# ---------- invoicing (Green Invoice / morning) ----------


class InvoicingAccount(OrgRow, Base):
    """The organization's connection to its invoicing provider: one per organization. The API key is
    encrypted at rest and never returned; only the Managing Director sets it (docs/SECURITY.md)."""

    __tablename__ = "invoicing_accounts"

    provider: Mapped[str] = mapped_column(String(32), default="greeninvoice")
    environment: Mapped[InvoicingEnvironment] = mapped_column(enum_column(InvoicingEnvironment))
    key_id: Mapped[str] = mapped_column(EncryptedString(500))
    key_secret: Mapped[str] = mapped_column(EncryptedString(500))
    key_hint: Mapped[str] = mapped_column(String(8))  # the key id's last characters, to recognise it
    issue_on_verify: Mapped[bool] = mapped_column(Boolean, default=True)
    connected_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (UniqueConstraint("organization_id", name="uq_invoicing_accounts_one_per_organization"),)


class IssuedDocument(OrgRow, Base):
    """An invoice-receipt (320) or receipt (400) for a verified payment, issued in the provider.

    One per payment (unique): a payment is never invoiced twice. `reference` is written into the
    document's description, so a document whose outcome is unknown can be found before any retry.
    The API may add rows and change only the outcome columns (column-level grant in the migration).
    """

    __tablename__ = "issued_documents"

    payment_id: Mapped[uuid.UUID] = mapped_column()
    provider: Mapped[str] = mapped_column(String(32))
    environment: Mapped[InvoicingEnvironment] = mapped_column(enum_column(InvoicingEnvironment))
    document_type: Mapped[int] = mapped_column(SmallInteger)  # 320 invoice-receipt, 400 receipt
    reference: Mapped[str] = mapped_column(String(32))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[DocumentStatus] = mapped_column(enum_column(DocumentStatus), default=DocumentStatus.pending)
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0)
    external_id: Mapped[str | None] = mapped_column(String(64))
    number: Mapped[str | None] = mapped_column(String(32))
    url: Mapped[str | None] = mapped_column(String(500))
    error: Mapped[str | None] = mapped_column(String(300))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            org_fk("payment_id", "payments"),
            UniqueConstraint("organization_id", "payment_id"),
            UniqueConstraint("reference"),
            Index("ix_issued_documents_status", "organization_id", "status"),
            CheckConstraint("(status = 'issued') = (issued_at IS NOT NULL)", name="issued_when_done"),
        )


# ---------- feedback from the people using the system ----------


class FeedbackKind(enum.StrEnum):
    problem = "problem"
    suggestion = "suggestion"
    question = "question"
    error = "error"  # sent by the app itself when something fails; no personal data


class FeedbackStatus(enum.StrEnum):
    new = "new"
    in_progress = "in_progress"
    done = "done"
    wont_do = "wont_do"


class Feedback(OrgRow, Base):
    """A problem, suggestion or question from someone using the system, or an error the app ran into.

    Read and answered by support (SUPPORT_EMAILS) inside the organization's own data, like any other row.
    An error the app reports again while still open adds to `occurrences` instead of a new row.
    """

    __tablename__ = "feedback"

    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[FeedbackKind] = mapped_column(enum_column(FeedbackKind))
    status: Mapped[FeedbackStatus] = mapped_column(enum_column(FeedbackStatus), default=FeedbackStatus.new)
    body: Mapped[str] = mapped_column(Text)
    page: Mapped[str | None] = mapped_column(String(200))  # the app's address where it was sent, without the query
    reporter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    fingerprint: Mapped[str | None] = mapped_column(String(64))  # errors: the same error on the same page
    occurrences: Mapped[int] = mapped_column(Integer, default=1)

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (
            UniqueConstraint("organization_id", "number"),
            Index("ix_feedback_fingerprint", "organization_id", "fingerprint"),
            CheckConstraint("occurrences >= 1", name="occurrences_positive"),
            CheckConstraint("(kind = 'error') = (fingerprint IS NOT NULL)", name="fingerprint_for_errors"),
        )


class FeedbackNote(OrgRow, Base):
    """The conversation on a feedback item: append-only, like an issue's history."""

    __tablename__ = "feedback_notes"

    feedback_id: Mapped[uuid.UUID] = mapped_column(index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    from_support: Mapped[bool] = mapped_column(Boolean)
    body: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @classmethod
    def __extra_args__(cls) -> tuple:
        return (org_fk("feedback_id", "feedback"),)
