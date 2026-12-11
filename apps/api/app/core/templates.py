"""Form and message templates: plain text with {{placeholders}} and a few line markers.

The same rules as the screens (apps/admin/src/data/templates.ts), so a document or a message reads the
same whether the browser or the server makes it.

Line markers (for documents; messages are sent as plain text):
  # Title    ## Section    ### Subsection    - bullet    [ ] checkbox    --- divider
Underscores ("______") are kept as blanks to fill in by hand.
"""

import re
from dataclasses import dataclass

COMPANY = [
    "company.name",
    "company.taxId",
    "company.representative",
    "company.phone",
    "company.email",
    "company.address",
    "company.bankDetails",
    "today",
]
PROPERTY = [
    "property.fullAddress",
    "property.address",
    "property.city",
    "property.unit",
    "property.floor",
    "property.kind",
    "property.area",
    "property.rooms",
    "property.number",
    "property.partOf",
    "property.block",
    "property.parcel",
]
OWNER = ["owner.name", "owner.phone", "owner.email", "owner.taxId"]
CUSTOMER = ["customer.name", "customer.number", "customer.phone", "customer.email", "customer.taxId", "customer.billingAddress"]
TENANT = ["tenant.name", "tenant.phone", "tenant.email", "tenant.taxId"]
LEASE = ["lease.start", "lease.end", "lease.rent"]
ISSUE = ["issue.number", "issue.title", "issue.description", "issue.category", "issue.location", "issue.urgency", "issue.opened"]
PROFESSIONAL = ["professional.name", "professional.phone"]
AGREEMENT = [
    "agreement.number",
    "agreement.start",
    "agreement.end",
    "agreement.fee",
    "agreement.billing",
    "agreement.approvalThreshold",
    "agreement.properties",
    "agreement.owners",
]
REQUEST = ["request.number", "request.description", "request.amount", "request.paid", "request.balance", "request.due"]

# The placeholders each record type can fill.
FIELDS: dict[str, list[str]] = {
    "lease": [*LEASE, *TENANT, *PROPERTY, *OWNER, *COMPANY],
    "property": [*PROPERTY, *OWNER, *COMPANY],
    "customer": [*CUSTOMER, *COMPANY],
    "tenant": [*TENANT, *COMPANY],
    "issue": [*ISSUE, *PROPERTY, *OWNER, *PROFESSIONAL, *COMPANY],
    "payment_request": [*REQUEST, *CUSTOMER, *COMPANY],
    # The main property's fields too, for documents about one property (a power of attorney, a quote).
    "agreement": [*AGREEMENT, *CUSTOMER, *PROPERTY, *COMPANY],
}

# Fields whose value may span lines (a list of properties, a description); all others are one line.
MULTILINE = {"agreement.properties", "agreement.owners", "issue.description"}

# What an agreement template must use, so the document states every detail of the record and imports back.
AGREEMENT_REQUIRED = [
    "customer.name",
    "customer.taxId",
    "customer.phone",
    "customer.email",
    "customer.billingAddress",
    "agreement.start",
    "agreement.end",
    "agreement.fee",
    "agreement.billing",
    "agreement.approvalThreshold",
    "agreement.properties",
]

PLACEHOLDER = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
_LINE_BREAKS = re.compile(r"\s*[\r\n]+\s*")


def missing_required(body: str, required: list[str]) -> list[str]:
    """Required fields the template body does not use."""
    used = {m.group(1) for m in PLACEHOLDER.finditer(body)}
    return [key for key in required if key not in used]


@dataclass
class Rendered:
    text: str
    missing: list[str]
    unknown: list[str]


def render(body: str, context: str, values: dict[str, str | None]) -> Rendered:
    """Replaces {{key}} with its value.

    A known field without a value becomes "—" and is reported in `missing`; a key the record type does
    not offer is left as written and reported in `unknown`.
    """
    known = set(FIELDS[context])
    missing: dict[str, None] = {}  # dicts keep the order of first appearance, like the screens' Sets
    unknown: dict[str, None] = {}

    def replace(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in known:
            unknown[key] = None
            return m.group(0)
        # A value is inserted as plain text: a line break inside a one-line field (a name pasted with an
        # Enter) must not start a new heading or bullet. Values are never expanded again.
        raw = values.get(key)
        value = None if raw is None else raw.strip() if key in MULTILINE else _LINE_BREAKS.sub(" ", raw).strip()
        if not value:
            missing[key] = None
            return "—"
        return value

    text = PLACEHOLDER.sub(replace, body)
    return Rendered(text=text, missing=list(missing), unknown=list(unknown))


def to_blocks(text: str) -> list[dict[str, str]]:
    """Splits rendered text into blocks for a printable document."""
    blocks: list[dict[str, str]] = []
    for raw in text.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith("### "):
            blocks.append({"type": "subsection", "text": line[4:]})
        elif line.startswith("## "):
            blocks.append({"type": "section", "text": line[3:]})
        elif line.startswith("# "):
            blocks.append({"type": "title", "text": line[2:]})
        elif line.startswith("- "):
            blocks.append({"type": "bullet", "text": line[2:]})
        elif re.match(r"^\[\s?\]\s", line):
            blocks.append({"type": "checkbox", "text": re.sub(r"^\[\s?\]\s", "", line)})
        elif re.fullmatch(r"-{3,}", line.strip()):
            blocks.append({"type": "divider"})
        else:
            blocks.append({"type": "paragraph", "text": line})
    return blocks
