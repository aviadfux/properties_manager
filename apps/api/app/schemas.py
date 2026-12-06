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
    Channel,
    CustomerStatus,
    IssueCategory,
    IssueEventKind,
    IssueStatus,
    Language,
    PartyKind,
    PropertyKind,
    Role,
    Urgency,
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
