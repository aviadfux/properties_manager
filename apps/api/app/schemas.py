"""What the API accepts and returns. JSON uses camelCase, like the screens (apps/admin/src/domain/types.ts)."""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, model_validator
from pydantic.alias_generators import to_camel

from app.db.models import (
    ActorType,
    AgreementSource,
    BillingFrequency,
    Channel,
    CustomerStatus,
    DocumentStatus,
    FeedbackKind,
    FeedbackStatus,
    FeeModel,
    FormContext,
    InvoicingEnvironment,
    IssueCategory,
    IssueEventKind,
    IssueStatus,
    Language,
    MessageChannel,
    MessageStatus,
    PartyKind,
    PaymentMethod,
    PaymentStatus,
    PropertyKind,
    ReminderAnchor,
    Role,
    RuleChannel,
    TemplateKind,
    Urgency,
    VatMode,
)


class Api(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True, str_strip_whitespace=True)


def _e164(value: str) -> str:
    if not re.fullmatch(r"\+[1-9]\d{6,14}", value):
        raise ValueError("phone must be in international format, e.g. +972501234567")
    return value


Phone = Annotated[str, AfterValidator(_e164)]

# ---------- auth ----------


class LoginIn(Api):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)
    code: str | None = Field(default=None, max_length=10)


class CodeIn(Api):
    code: str = Field(max_length=10)


class Me(Api):
    name: str
    email: str
    role: Role | None = None
    organization_id: uuid.UUID
    mfa_setup_required: bool


class FirstRunStatus(Api):
    available: bool  # the system is empty and registration from the browser is allowed
    registration: bool  # a further organization may be registered from the sign-in screen
    code_required: bool
    password_min_length: int


class FirstRunIn(Api):
    organization_name: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr = Field(max_length=320)
    password: str = Field(max_length=1024)
    language: Language = Language.he
    setup_code: str | None = Field(default=None, max_length=200)


class TotpSetup(Api):
    secret: str
    uri: str


# ---------- inputs: customers, tenants, properties, ownerships, leases ----------
# A *Update model has every field optional: only the fields sent are changed (PATCH).


class CustomerIn(Api):
    kind: PartyKind
    name: str = Field(min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=20)
    phone: Phone
    email: EmailStr | None = None
    billing_address: str | None = Field(default=None, max_length=300)
    preferred_language: Language = Language.he
    preferred_channel: Channel = Channel.whatsapp
    notes: str | None = Field(default=None, max_length=5000)


class CustomerUpdate(Api):
    kind: PartyKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=20)  # empty string removes it
    phone: Phone | None = None
    email: EmailStr | None = None
    billing_address: str | None = Field(default=None, max_length=300)
    preferred_language: Language | None = None
    preferred_channel: Channel | None = None
    status: CustomerStatus | None = None
    notes: str | None = Field(default=None, max_length=5000)


class TenantIn(Api):
    kind: PartyKind
    name: str = Field(min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=20)
    phone: Phone
    email: EmailStr | None = None
    preferred_language: Language = Language.he
    notes: str | None = Field(default=None, max_length=5000)


class TenantUpdate(Api):
    kind: PartyKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=20)
    phone: Phone | None = None
    email: EmailStr | None = None
    preferred_language: Language | None = None
    notes: str | None = Field(default=None, max_length=5000)


class PropertyIn(Api):
    kind: PropertyKind
    parent_id: uuid.UUID | None = None
    address: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    unit: str | None = Field(default=None, max_length=20)
    floor: int | None = Field(default=None, ge=-10, le=200)
    area_sqm: Decimal | None = Field(default=None, gt=0, max_digits=8, decimal_places=2)
    rooms: Decimal | None = Field(default=None, gt=0, max_digits=4, decimal_places=1)
    block: str | None = Field(default=None, max_length=20)
    parcel: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=5000)


class PropertyUpdate(Api):
    kind: PropertyKind | None = None
    parent_id: uuid.UUID | None = None  # null makes it stand on its own
    address: str | None = Field(default=None, min_length=1, max_length=200)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    unit: str | None = Field(default=None, max_length=20)
    floor: int | None = Field(default=None, ge=-10, le=200)
    area_sqm: Decimal | None = Field(default=None, gt=0, max_digits=8, decimal_places=2)
    rooms: Decimal | None = Field(default=None, gt=0, max_digits=4, decimal_places=1)
    block: str | None = Field(default=None, max_length=20)
    parcel: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=5000)


def _dates_in_order(start: date | None, end: date | None) -> None:
    if start and end and end < start:
        raise ValueError("end_date must not be before start_date")


class OwnershipIn(Api):
    customer_id: uuid.UUID
    property_id: uuid.UUID
    share_percent: Decimal = Field(default=Decimal(100), gt=0, le=100, max_digits=5, decimal_places=2)
    start_date: date
    end_date: date | None = None  # empty: owns it now

    @model_validator(mode="after")
    def _check(self):
        _dates_in_order(self.start_date, self.end_date)
        return self


class OwnershipUpdate(Api):
    share_percent: Decimal | None = Field(default=None, gt=0, le=100, max_digits=5, decimal_places=2)
    end_date: date | None = None  # set when the property is sold


class LeaseIn(Api):
    property_id: uuid.UUID
    tenant_id: uuid.UUID
    start_date: date
    end_date: date
    monthly_rent_minor: int = Field(ge=0, le=10**11)  # agorot

    @model_validator(mode="after")
    def _check(self):
        _dates_in_order(self.start_date, self.end_date)
        return self


class LeaseUpdate(Api):
    start_date: date | None = None
    end_date: date | None = None
    monthly_rent_minor: int | None = Field(default=None, ge=0, le=10**11)


# ---------- inputs: issues, professionals, service areas ----------


def _distinct[T](values: list[T]) -> list[T]:
    return list(dict.fromkeys(values))


City = Annotated[str, Field(min_length=1, max_length=100)]


class ActorRefIn(Api):
    type: ActorType
    id: uuid.UUID


class IssueIn(Api):
    property_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)
    category: IssueCategory
    location: str | None = Field(default=None, max_length=200)
    urgency: Urgency = Urgency.normal
    reporter: ActorRefIn | None = None  # empty: the signed-in user
    assignee_id: uuid.UUID | None = None
    professional_id: uuid.UUID | None = None


class IssueUpdate(Api):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    category: IssueCategory | None = None
    location: str | None = Field(default=None, max_length=200)
    urgency: Urgency | None = None  # verified by an employee (spec §7)


class StatusIn(Api):
    status: IssueStatus
    resolution: str | None = Field(default=None, max_length=5000)  # required to close
    actual_cost_minor: int | None = Field(default=None, ge=0, le=10**11)  # required to close; 0 = no cost
    note: str | None = Field(default=None, max_length=5000)  # why, kept in the issue's history


class NoteIn(Api):
    body: str = Field(min_length=1, max_length=5000)
    internal: bool = True  # internal notes are never shown to tenants


class AssigneeIn(Api):
    assignee_id: uuid.UUID | None  # null: nobody


class ProfessionalChoiceIn(Api):
    professional_id: uuid.UUID | None  # null: removes the professional


class ProfessionalIn(Api):
    kind: PartyKind
    name: str = Field(min_length=1, max_length=200)
    contact_name: str | None = Field(default=None, max_length=200)
    tax_id: str | None = Field(default=None, max_length=20)
    phone: Phone
    email: EmailStr | None = None
    trades: Annotated[list[IssueCategory], AfterValidator(_distinct)] = Field(default_factory=list, max_length=20)
    service_area_ids: Annotated[list[uuid.UUID], AfterValidator(_distinct)] = Field(default_factory=list, max_length=50)
    extra_cities: Annotated[list[City], AfterValidator(_distinct)] = Field(default_factory=list, max_length=100)
    rating: int | None = Field(default=None, ge=1, le=5)
    active: bool = True
    notes: str | None = Field(default=None, max_length=5000)


class ProfessionalUpdate(Api):
    kind: PartyKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    contact_name: str | None = Field(default=None, max_length=200)
    tax_id: str | None = Field(default=None, max_length=20)
    phone: Phone | None = None
    email: EmailStr | None = None
    trades: Annotated[list[IssueCategory], AfterValidator(_distinct)] | None = Field(default=None, max_length=20)
    service_area_ids: Annotated[list[uuid.UUID], AfterValidator(_distinct)] | None = Field(default=None, max_length=50)
    extra_cities: Annotated[list[City], AfterValidator(_distinct)] | None = Field(default=None, max_length=100)
    rating: int | None = Field(default=None, ge=1, le=5)
    active: bool | None = None
    notes: str | None = Field(default=None, max_length=5000)


class ServiceAreaIn(Api):
    name: str = Field(min_length=1, max_length=100)
    cities: Annotated[list[City], AfterValidator(_distinct)] = Field(default_factory=list, max_length=500)


class ServiceAreaUpdate(Api):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    cities: Annotated[list[City], AfterValidator(_distinct)] | None = Field(default=None, max_length=500)


# ---------- outputs: records ----------


class CustomerOut(Api):
    id: uuid.UUID
    number: int
    kind: PartyKind
    name: str
    tax_id_masked: str | None  # the full number only through "reveal", which is logged
    phone: str
    email: str | None
    billing_address: str | None
    preferred_language: Language
    preferred_channel: Channel
    status: CustomerStatus
    notes: str | None


class TenantOut(Api):
    id: uuid.UUID
    number: int
    kind: PartyKind
    name: str
    tax_id_masked: str | None
    phone: str
    email: str | None
    preferred_language: Language
    notes: str | None


class TaxIdOut(Api):
    tax_id: str | None


class PropertyOut(Api):
    id: uuid.UUID
    number: int
    kind: PropertyKind
    parent_id: uuid.UUID | None
    address: str
    city: str
    unit: str | None
    floor: int | None
    area_sqm: float | None  # numbers in JSON, as the screens expect
    rooms: float | None
    block: str | None
    parcel: str | None
    notes: str | None


class OwnershipOut(Api):
    id: uuid.UUID
    customer_id: uuid.UUID
    property_id: uuid.UUID
    share_percent: float
    start_date: date
    end_date: date | None


class LeaseOut(Api):
    id: uuid.UUID
    property_id: uuid.UUID
    tenant_id: uuid.UUID
    start_date: date
    end_date: date
    monthly_rent_minor: int
    currency: str


class UserOut(Api):
    """A member of the organization's team."""

    id: uuid.UUID
    name: str
    email: str
    role: Role
    active: bool


class ServiceAreaOut(Api):
    id: uuid.UUID
    name: str
    cities: list[str]


class ProfessionalOut(Api):
    id: uuid.UUID
    number: int
    kind: PartyKind
    name: str
    contact_name: str | None
    tax_id_masked: str | None
    phone: str
    email: str | None
    trades: list[IssueCategory]
    service_area_ids: list[uuid.UUID]
    extra_cities: list[str]
    rating: int | None
    active: bool
    notes: str | None


# ---------- outputs: what the screens show (apps/admin/src/data/api.ts view types) ----------


class Owner(Api):
    customer: CustomerOut
    share_percent: float


class Units(Api):
    occupied: int
    total: int


class PropertyRow(PropertyOut):
    owners: list[Owner]
    owners_from: PropertyOut | None  # set when the owners are inherited from a larger property
    tenants: list[TenantOut]
    occupancy: Literal["occupied", "vacant", "partial"]
    units: Units | None  # for properties that contain others
    parts: int
    open_issues: int
    depth: int


class LeaseRow(LeaseOut):
    property: PropertyOut
    tenant: TenantOut
    customer: CustomerOut | None
    days_left: int


class ActorSummary(Api):
    type: ActorType
    id: uuid.UUID
    name: str


class IssueRow(Api):
    id: uuid.UUID
    number: int
    property_id: uuid.UUID
    customer_id: uuid.UUID  # the managing customer when the issue was opened
    reporter: ActorSummary
    assignee_id: uuid.UUID | None
    professional_id: uuid.UUID | None
    title: str
    description: str
    category: IssueCategory
    location: str | None
    urgency: Urgency
    status: IssueStatus
    opened_at: datetime
    closed_at: datetime | None
    resolution: str | None
    actual_cost_minor: int | None
    property: PropertyOut
    customer: CustomerOut
    assignee: UserOut | None
    professional: ProfessionalOut | None


class ActorRef(Api):
    type: ActorType
    id: uuid.UUID


class IssueEventOut(Api):
    id: uuid.UUID
    issue_id: uuid.UUID
    kind: IssueEventKind
    actor: ActorRef
    actor_name: str
    from_status: IssueStatus | None
    to_status: IssueStatus | None
    assignee_id: uuid.UUID | None
    assignee_name: str | None
    professional_id: uuid.UUID | None
    professional_name: str | None
    body: str | None
    internal: bool
    at: datetime


class IssueDetail(Api):
    issue: IssueRow
    part_of: list[PropertyOut]  # outermost first
    events: list[IssueEventOut]  # oldest first


class CityJobs(Api):
    city: str
    jobs: int


class ProfessionalRow(ProfessionalOut):
    areas: list[ServiceAreaOut]
    coverage: list[str]  # every city served: the regions' cities plus extra cities
    working_now: list[CityJobs]  # where their open jobs are, busiest first
    open_jobs: int
    total_jobs: int


class ProfessionalOption(ProfessionalRow):
    matches_trade: bool
    matches_area: bool
    nearby_now: int


class ProfessionalDetail(Api):
    professional: ProfessionalRow
    issues: list[IssueRow]  # newest first
    total_cost_minor: int


class OwnershipEvent(Api):
    kind: Literal["ownership"]
    date: date
    end_date: date | None
    property: PropertyOut
    customer: CustomerOut
    share_percent: float


class LeaseEvent(Api):
    kind: Literal["lease"]
    date: date
    end_date: date
    lease: LeaseRow


class HistorySummary(Api):
    leases: int
    tenants: int
    issues: int
    repair_cost_minor: int
    professionals: int


class IssueHistoryEvent(Api):
    kind: Literal["issue"]
    date: date
    issue: IssueRow


class History(Api):
    events: list[OwnershipEvent | LeaseEvent | IssueHistoryEvent]  # newest first
    summary: HistorySummary


class CustomerRow(CustomerOut):
    properties: int
    tenants: int
    open_issues: int
    urgent_issues: int


class TenantLease(Api):
    tenant: TenantOut
    lease: LeaseRow


class PastProperty(Api):
    property: PropertyOut
    end_date: date


class CustomerDetail(Api):
    customer: CustomerOut
    properties: list[PropertyRow]
    tenants: list[TenantLease]
    issues: list[IssueRow]
    past_properties: list[PastProperty]
    history: History


class PropertyDetail(Api):
    property: PropertyRow
    part_of: list[PropertyOut]  # outermost first
    parts: list[PropertyRow]
    leases: list[LeaseRow]  # newest first
    issues: list[IssueRow]
    history: History


class TenantRow(TenantOut):
    leases: list[LeaseRow]
    open_issues: int


class TenantDetail(Api):
    tenant: TenantOut
    leases: list[LeaseRow]
    issues: list[IssueRow]


# ---------- organization details, form templates, management agreements ----------

TemplateText = Annotated[str, Field(max_length=50_000)]


class OrganizationOut(Api):
    id: uuid.UUID
    name: str
    default_language: Language
    tax_id: str | None = None
    representative: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    bank_details: str | None = None
    vat_mode: VatMode = VatMode.before_vat
    vat_rate: float = 18.0  # percent


class OrganizationUpdate(Api):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    default_language: Language | None = None
    tax_id: str | None = Field(default=None, max_length=20)
    representative: str | None = Field(default=None, max_length=200)
    phone: Phone | None = None
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=300)
    bank_details: str | None = Field(default=None, max_length=300)
    vat_mode: VatMode | None = None
    vat_rate: Decimal | None = Field(default=None, ge=0, lt=100, max_digits=4, decimal_places=2)


# ---------- invoicing (Green Invoice) ----------


class InvoicingAccountOut(Api):
    """The connection, without the key: it is never shown again once saved."""

    connected: bool
    provider: str | None = None
    environment: InvoicingEnvironment | None = None
    key_hint: str | None = None  # the key id's last characters
    issue_on_verify: bool = False
    checked_at: datetime | None = None


class InvoicingAccountIn(Api):
    environment: InvoicingEnvironment
    key_id: str = Field(min_length=4, max_length=200)
    key_secret: str = Field(min_length=4, max_length=400)
    issue_on_verify: bool = True


class InvoicingAccountUpdate(Api):
    issue_on_verify: bool


class IssuedDocumentOut(Api):
    id: uuid.UUID
    payment_id: uuid.UUID
    payment_request_id: uuid.UUID
    request_number: int
    customer_id: uuid.UUID
    customer_name: str
    environment: InvoicingEnvironment
    document_type: int  # 320 invoice-receipt, 400 receipt
    amount_minor: int
    status: DocumentStatus
    attempts: int
    number: str | None = None
    url: str | None = None
    error: str | None = None
    issued_at: datetime | None = None
    created_at: datetime


class InvoicingClientIn(Api):
    client_id: str | None = Field(default=None, max_length=64)  # empty: unlink


def _body_not_empty(body: dict[Language, str] | None) -> None:
    if body is not None and not any(text.strip() for text in body.values()):
        raise ValueError("body needs the text in at least one language")


class FormTemplateIn(Api):
    name: str = Field(min_length=1, max_length=200)
    context: FormContext
    kind: TemplateKind
    body: dict[Language, TemplateText]
    importable: bool = False

    @model_validator(mode="after")
    def _check(self):
        _body_not_empty(self.body)
        if self.importable and self.context != FormContext.agreement:
            raise ValueError("only an agreement template can be importable")
        return self


class FormTemplateUpdate(Api):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    context: FormContext | None = None
    kind: TemplateKind | None = None
    body: dict[Language, TemplateText] | None = None
    importable: bool | None = None

    @model_validator(mode="after")
    def _check(self):
        _body_not_empty(self.body)
        return self


class FormTemplateOut(Api):
    id: uuid.UUID
    name: str
    context: FormContext
    kind: TemplateKind
    body: dict[Language, str]
    importable: bool
    updated_at: datetime
    # An importable template: the fields it must use and does not, per language (an empty map when complete).
    missing_required: dict[Language, list[str]] = {}


class FormRecord(Api):
    id: uuid.UUID
    label: str


class CheckOut(Api):
    code: str
    level: Literal["error", "warning"]
    detail: str | None = None


class AgreementTermsIn(Api):
    """The terms of an agreement. Dates and fee are checked like the screens do (app/core/checks.py)."""

    property_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    start_date: date | None = None
    end_date: date | None = None
    fee_model: FeeModel
    fee_minor: int | None = None  # the monthly amount, or the monthly minimum; agorot
    fee_percent: Decimal | None = Field(default=None, max_digits=5, decimal_places=2)
    plus_vat: bool = False
    billing_frequency: BillingFrequency = BillingFrequency.monthly
    approval_threshold_minor: int | None = None
    language: Language = Language.he


class AgreementIn(AgreementTermsIn):
    customer_id: uuid.UUID


class ImportCustomerIn(Api):
    """The owner's details as a person checked them; normalized when saved (E.164 phone, digits-only ID)."""

    kind: PartyKind
    name: str = Field(max_length=200)
    phone: str = Field(max_length=40)
    preferred_language: Language = Language.he
    tax_id: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=320)
    billing_address: str | None = Field(default=None, max_length=300)


class PropertyRefIn(Api):
    """A property of a contract: an existing one (`id`), or a new one to create with the import (`new`)."""

    id: uuid.UUID | None = None
    new: PropertyIn | None = None

    @model_validator(mode="after")
    def _check(self):
        if (self.id is None) == (self.new is None):
            raise ValueError("give either id or new")
        return self


class ImportTermsIn(AgreementTermsIn):
    file_name: str | None = Field(default=None, max_length=255)  # the document's name; never its text
    # In the document's order, the main property first; when given, it replaces property_ids.
    properties: list[PropertyRefIn] | None = Field(default=None, max_length=500)


Share = Annotated[Decimal, Field(gt=0, le=100, max_digits=5, decimal_places=2)]


class CoOwnerIn(Api):
    customer: "ImportCustomerIn"
    existing_customer_id: uuid.UUID | None = None
    share_percent: Share | None = None  # empty: equal shares


class AgreementImportIn(Api):
    customer: ImportCustomerIn
    existing_customer_id: uuid.UUID | None = None  # link to this customer instead of creating one
    agreement: ImportTermsIn
    unmatched_addresses: list[Annotated[str, Field(max_length=500)]] = Field(default_factory=list, max_length=100)
    co_owners: list[CoOwnerIn] = Field(default_factory=list, max_length=20)
    owner_share_percent: Share | None = None  # empty: equal shares with the co-owners
    # Record who owns the agreement's properties, from `ownership_start` (the agreement's start when empty).
    # Only for properties without owners: an existing owner is never replaced by an import.
    record_ownership: bool = True
    ownership_start: date | None = None


class ImportResult(Api):
    customer_id: uuid.UUID
    agreement_id: uuid.UUID
    created: bool
    filled: list[str]  # the existing customer's empty details the import filled in: taxId, email, billingAddress
    co_owner_ids: list[uuid.UUID] = []
    created_property_ids: list[uuid.UUID] = []
    ownerships_created: int = 0
    properties_with_owners: list[uuid.UUID] = []  # already had owners: left as they were


class ImportTenantIn(Api):
    kind: PartyKind
    name: str = Field(max_length=200)
    phone: str = Field(max_length=40)
    preferred_language: Language = Language.he
    tax_id: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=320)


class LeaseTenantIn(Api):
    tenant: ImportTenantIn
    existing_tenant_id: uuid.UUID | None = None  # link to this tenant instead of creating one


class LandlordIn(Api):
    """The landlord as the lease names them: compared with the property's owners, never saved."""

    name: str | None = Field(default=None, max_length=200)
    tax_id: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=320)


class LeaseImportIn(Api):
    tenants: list[LeaseTenantIn] = Field(max_length=10)
    property: PropertyRefIn
    start_date: date | None = None
    end_date: date | None = None
    monthly_rent_minor: int | None = None  # agorot; each tenant's row carries the contract's rent
    landlord: LandlordIn | None = None
    file_name: str | None = Field(default=None, max_length=255)


class LeaseImportResult(Api):
    property_id: uuid.UUID
    property_created: bool
    tenant_ids: list[uuid.UUID]
    created: list[bool]  # per tenant: created, or an existing tenant
    filled: list[list[str]]  # per tenant: the existing tenant's empty details the import filled in
    lease_ids: list[uuid.UUID]


# ---------- reading a contract ----------


class ContractTextIn(Api):
    text: str = Field(min_length=1, max_length=300_000)
    kind: Literal["auto", "agreement", "lease"] = "auto"


class ContractText(Api):
    text: str
    recognized_pages: int = 0  # scanned pages read by text recognition: the screens ask for extra care
    unread_pages: int = 0  # scanned pages the server could not read


class FoundOut(Api):
    """A value read from the document, with the line it came from: "label" after "Name:", "pattern" from free text (check it)."""

    value: str | int | float | bool
    line: str
    how: Literal["label", "pattern"]


class PersonMatch(Api):
    id: uuid.UUID
    number: int
    name: str
    by: Literal["taxId", "email", "phone"]


class PersonReading(Api):
    kind: FoundOut
    name: FoundOut | None = None
    tax_id: FoundOut | None = None
    phone: FoundOut | None = None
    email: FoundOut | None = None
    address: FoundOut | None = None
    billing_address: FoundOut | None = None
    matches: list[PersonMatch]  # existing customers (owners) or tenants that look like the same person


class PropertyReading(Api):
    text: FoundOut
    property: PropertyOut | None = None  # the existing property it refers to
    parts: dict[str, str | int | float]  # to create it when there is none: address, unit, city, block, parcel, floor, rooms


class AgreementReading(Api):
    language: Language
    customer: PersonReading
    co_owners: list[PersonReading]
    terms: dict[str, FoundOut]  # startDate, endDate, feeModel, feePercent, feeMinor, plusVat, billingFrequency, approvalThresholdMinor
    properties: list[PropertyReading]
    warnings: list[str]


class LeaseReading(Api):
    language: Language
    tenants: list[PersonReading]
    landlord: PersonReading | None = None
    terms: dict[str, FoundOut]  # startDate, endDate, monthlyRentMinor
    properties: list[PropertyReading]
    warnings: list[str]


class ContractReading(Api):
    kind: Literal["agreement", "lease"]
    agreement: AgreementReading | None = None
    lease: LeaseReading | None = None
    recognized_pages: int = 0
    unread_pages: int = 0


class SignIn(Api):
    on: date | None = None  # today when empty


class CustomerMatchIn(Api):
    tax_id: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)


class PropertyMatchIn(Api):
    addresses: list[Annotated[str, Field(max_length=500)]] = Field(max_length=100)


class AgreementOut(Api):
    id: uuid.UUID
    number: int
    customer_id: uuid.UUID
    property_ids: list[uuid.UUID]  # main property first
    start_date: date
    end_date: date | None = None
    fee_model: FeeModel
    fee_minor: int | None = None
    fee_percent: float | None = None
    plus_vat: bool
    billing_frequency: BillingFrequency
    approval_threshold_minor: int | None = None
    language: Language
    source: AgreementSource
    file_name: str | None = None
    signed_at: date | None = None
    created_at: datetime


class AgreementRow(AgreementOut):
    customer: CustomerOut
    properties: list[PropertyOut]
    status: Literal["draft", "upcoming", "active", "ended"]


class AgreementRecord(Api):
    """What the agreement's document must state (apps/admin/src/data/checks.ts, AgreementRecord)."""

    name: str
    tax_id: str | None = None  # full only for someone who may reveal ID numbers
    phone: str
    email: str | None = None
    billing_address: str | None = None
    start_date: date
    end_date: date | None = None
    fee_model: FeeModel
    fee_percent: float | None = None
    fee_minor: int | None = None
    plus_vat: bool
    billing_frequency: BillingFrequency
    approval_threshold_minor: int | None = None
    properties: list[str]


class CustomerMatch(Api):
    customer: CustomerOut
    by: Literal["taxId", "email", "phone"]


class PropertyMatch(Api):
    text: str
    property: PropertyOut | None = None


# ---------- payment requests, payments, messages (spec §5) ----------

MAX_AMOUNT = 100_000_000  # ₪1,000,000 in agorot: a typing mistake, not a real request
RequestStatus = Literal["scheduled", "sent", "partially_paid", "paid", "paused", "cancelled"]
Reason = Annotated[str, Field(min_length=1, max_length=300)]


class ReminderRuleIn(Api):
    anchor: ReminderAnchor
    offset_days: int = Field(ge=-60, le=120)
    channel: RuleChannel
    template_id: uuid.UUID
    active: bool = True


class ReminderRuleUpdate(Api):
    anchor: ReminderAnchor | None = None
    offset_days: int | None = Field(default=None, ge=-60, le=120)
    channel: RuleChannel | None = None
    template_id: uuid.UUID | None = None
    active: bool | None = None


class ReminderRuleOut(Api):
    id: uuid.UUID
    anchor: ReminderAnchor
    offset_days: int
    channel: RuleChannel
    template_id: uuid.UUID
    template_name: str
    active: bool


class PaymentRequestIn(Api):
    customer_id: uuid.UUID
    property_id: uuid.UUID | None = None
    description: str = Field(min_length=1, max_length=300)
    amount_minor: int = Field(gt=0, le=MAX_AMOUNT)
    issue_date: date | None = None  # empty: today; the request goes out with the next run of the reminder job
    due_date: date


class PauseIn(Api):
    reason: Reason
    review_date: date | None = None


class CancelIn(Api):
    reason: Reason


class SendIn(Api):
    channel: MessageChannel | None = None  # empty: the customer's preferred channel
    template_id: uuid.UUID | None = None  # empty: the schedule's template for where the request stands


class PaymentIn(Api):
    amount_minor: int = Field(gt=0, le=MAX_AMOUNT)
    paid_on: date
    method: PaymentMethod = PaymentMethod.bank_transfer
    note: str | None = Field(default=None, max_length=300)


class RejectIn(Api):
    reason: Reason


class MessageOut(Api):
    id: uuid.UUID
    payment_request_id: uuid.UUID
    customer_id: uuid.UUID
    rule_id: uuid.UUID | None
    template_id: uuid.UUID | None
    channel: MessageChannel
    to: str
    subject: str | None
    body: str
    status: MessageStatus
    at: datetime  # when it went out, or was prepared if it has not
    error: str | None
    whatsapp_url: str | None = None  # for a ready WhatsApp message: the pre-filled chat


class PaymentOut(Api):
    id: uuid.UUID
    payment_request_id: uuid.UUID
    amount_minor: int
    paid_on: date
    method: PaymentMethod
    note: str | None
    status: PaymentStatus
    recorded_by: uuid.UUID
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    rejected_reason: str | None
    created_at: datetime


class NextReminder(Api):
    date: date
    channel: MessageChannel
    template_name: str


class PaymentRequestRow(Api):
    id: uuid.UUID
    number: int
    customer: CustomerOut
    property: PropertyOut | None
    description: str
    amount_minor: int
    paid_minor: int  # verified payments only
    pending_minor: int  # recorded, waiting for verification
    balance_minor: int
    currency: str
    issue_date: date
    due_date: date
    status: RequestStatus
    paused_reason: str | None
    review_date: date | None
    cancelled_reason: str | None
    overdue_days: int  # 0 when not overdue
    next_reminder: NextReminder | None
    messages: list[MessageOut]  # newest first
    ready: MessageOut | None  # a WhatsApp message waiting to be sent by hand
    payments: list[PaymentOut]  # newest first


class PaymentToVerify(PaymentOut):
    request_number: int
    customer: CustomerOut


class ReadyMessage(MessageOut):
    request_number: int
    customer: CustomerOut


class ReminderRun(Api):
    on: date
    prepared: int  # messages created by this run
    sent: int  # emails sent
    failed: int


# ---------- overview: to-do, dashboard, search (spec §3) ----------


class TodoItem(Api):
    """One thing that needs a decision. Which fields are set depends on `kind`."""

    kind: Literal["urgent_issue", "approval", "verify_payment", "lease_ending", "send_whatsapp", "review_paused", "document_failed"]
    priority: int  # 0 most urgent
    issue: IssueRow | None = None  # urgent_issue, approval
    waiting_days: int | None = None  # approval
    lease: LeaseRow | None = None  # lease_ending
    payment: PaymentOut | None = None  # verify_payment
    message: MessageOut | None = None  # send_whatsapp
    customer: CustomerOut | None = None  # verify_payment, send_whatsapp, review_paused
    request_id: uuid.UUID | None = None  # verify_payment, send_whatsapp, review_paused
    request_number: int | None = None
    review_date: date | None = None  # review_paused
    document: IssuedDocumentOut | None = None  # document_failed: a Green Invoice document to retry


class CollectionsOut(Api):
    month: date
    due_minor: int
    verified_minor: int
    unverified_minor: int  # recorded, not yet verified: never counted as collected
    updated_at: datetime


class DebtBucket(Api):
    bucket: Literal["0-30", "31-60", "61-90", "90+"]
    amount_minor: int
    customers: int


class StatusCount(Api):
    status: IssueStatus
    count: int


class IssueSummary(Api):
    open: int
    urgent: int
    awaiting_approval: int
    oldest_approval_days: int
    by_status: list[StatusCount]


class Occupancy(Api):
    occupied: int
    vacant: int


class DashboardOut(Api):
    """Parts the role may not read are null."""

    collections: CollectionsOut | None
    debt_aging: list[DebtBucket] | None
    issues: IssueSummary | None
    leases_ending: list[LeaseRow] | None
    occupancy: Occupancy | None


class SearchResult(Api):
    kind: Literal["customer", "property", "tenant", "issue", "professional"]
    id: uuid.UUID
    label: str
    sub: str


# ---------- feedback ----------

PagePath = Annotated[str, Field(max_length=200, pattern=r"^/[^?#]*$")]  # the app's address, never its query


class FeedbackIn(Api):
    kind: Literal["problem", "suggestion", "question"]
    body: str = Field(min_length=1, max_length=4000)
    page: PagePath | None = None


class FeedbackNoteIn(Api):
    body: str = Field(min_length=1, max_length=4000)


class FeedbackStatusIn(Api):
    status: FeedbackStatus


class ErrorReportIn(Api):
    """What the app sends when something fails: the error's kind, its message (already redacted by the
    app, cleaned again here) and the page. Never the data on the page."""

    name: str = Field(min_length=1, max_length=80)
    message: str = Field(default="", max_length=1000)
    page: PagePath | None = None


class FeedbackNoteOut(Api):
    id: uuid.UUID
    body: str
    author_name: str
    from_support: bool
    at: datetime


class FeedbackRow(Api):
    id: uuid.UUID
    number: int
    kind: FeedbackKind
    status: FeedbackStatus
    body: str
    page: str | None
    occurrences: int
    reporter_name: str
    mine: bool
    created_at: datetime
    updated_at: datetime
    notes: list[FeedbackNoteOut]


class FeedbackList(Api):
    can_manage: bool  # support: sees everything, sets the status
    items: list[FeedbackRow]
