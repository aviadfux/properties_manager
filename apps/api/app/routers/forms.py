"""Form templates, and the values to generate a form from a record (rules: app/core/templates.py, forms.py).

The screens render the document themselves (print, PDF, Word): the API gives the template and the
values. Values print full ID numbers only for someone who may reveal them, and every generation is
written to the audit log — a generated document is an export of personal data.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app import messaging, views
from app.auth.deps import Ctx, require
from app.core.formatting import Locale
from app.core.forms import Forms, UnknownRecord
from app.core.templates import AGREEMENT_REQUIRED, missing_required
from app.db.models import FormContext, FormTemplate, Organization
from app.permissions import Permission, allowed
from app.routers.common import apply, changes, get_or_404, record
from app.schemas import FormRecord, FormTemplateIn, FormTemplateOut, FormTemplateUpdate

router = APIRouter(tags=["forms"])

# Generating a form from a record needs permission to read that kind of record.
READ_RECORD = {
    FormContext.lease: Permission.tenants_read,
    FormContext.property: Permission.properties_read,
    FormContext.customer: Permission.customers_read,
    FormContext.tenant: Permission.tenants_read,
    FormContext.issue: Permission.issues_read,
    FormContext.payment_request: Permission.payments_read,
    FormContext.agreement: Permission.agreements_read,
}


def _missing(t: FormTemplate) -> dict[str, list[str]]:
    """An importable template must state every detail of the agreement, in each of its languages."""
    if not t.importable:
        return {}
    gaps = {lang: missing_required(text, AGREEMENT_REQUIRED) for lang, text in t.body.items() if text.strip()}
    return {lang: keys for lang, keys in gaps.items() if keys}


def _out(t: FormTemplate) -> FormTemplateOut:
    fields = {k: getattr(t, k) for k in ("id", "name", "context", "kind", "body", "importable", "updated_at")}
    return FormTemplateOut.model_validate({**fields, "missing_required": _missing(t)})


def _check_template(t: FormTemplate) -> None:
    if t.importable and t.context != FormContext.agreement:
        raise HTTPException(422, "importable_agreement_only")
    if gaps := _missing(t):
        raise HTTPException(422, {"code": "missing_required_fields", "fields": gaps})


def _body(body: dict) -> dict[str, str]:
    """Stored by language code; a language with no text is left out."""
    return {str(lang): text for lang, text in body.items() if text.strip()}


@router.get("/api/form-templates")
def list_templates(ctx: Ctx = Depends(require(Permission.templates_read))) -> list[FormTemplateOut]:
    rows = ctx.db.scalars(select(FormTemplate).order_by(FormTemplate.kind, FormTemplate.name))
    return [_out(t) for t in rows]


@router.post("/api/form-templates", status_code=201)
def create_template(body: FormTemplateIn, ctx: Ctx = Depends(require(Permission.templates_write))) -> FormTemplateOut:
    t = FormTemplate(**{**body.model_dump(), "body": _body(body.body)}, organization_id=ctx.organization_id)
    _check_template(t)
    ctx.db.add(t)
    ctx.db.flush()
    record(ctx, "form_template.create", "form_template", t.id)
    ctx.db.refresh(t)
    return _out(t)


@router.get("/api/form-templates/{template_id}")
def get_template(template_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.templates_read))) -> FormTemplateOut:
    return _out(get_or_404(ctx, FormTemplate, template_id))


@router.patch("/api/form-templates/{template_id}")
def update_template(template_id: uuid.UUID, body: FormTemplateUpdate, ctx: Ctx = Depends(require(Permission.templates_write))) -> FormTemplateOut:
    t = get_or_404(ctx, FormTemplate, template_id)
    data = changes(body)
    for required in ("name", "context", "kind", "body", "importable"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    if "body" in data:
        data["body"] = _body(data["body"])
    changed = apply(t, data)
    _check_template(t)
    if changed:
        ctx.db.flush()
        record(ctx, "form_template.update", "form_template", t.id, changed)
        ctx.db.refresh(t)
    return _out(t)


def _forms(ctx: Ctx, context: FormContext) -> Forms:
    if not allowed(ctx.identity.role, READ_RECORD[context]):
        raise HTTPException(403, "not_allowed")
    reveal = allowed(ctx.identity.role, Permission.identifiers_reveal)
    if context == FormContext.payment_request:
        return messaging.forms(ctx.db, ctx.organization_id, messaging.load(ctx.db), reveal=reveal)
    m = views.load(ctx.db, ctx.organization_id)
    return Forms(
        maintenance=m,
        agreements=views.load_agreements(ctx.db, m),
        organization=ctx.db.get(Organization, ctx.organization_id),
        reveal=reveal,
    )


@router.get("/api/forms/records")
def form_records(context: FormContext, ctx: Ctx = Depends(require(Permission.templates_read))) -> list[FormRecord]:
    """The records a form of this type can be generated from, for the picker."""
    return [FormRecord.model_validate(r) for r in _forms(ctx, context).records(context)]


@router.get("/api/forms/values")
def form_values(
    context: FormContext,
    record_id: uuid.UUID = Query(alias="recordId"),
    locale: Locale = "he",
    ctx: Ctx = Depends(require(Permission.templates_read)),
) -> dict[str, str | None]:
    """The values for a template's {{placeholders}}, formatted in the form's language."""
    forms = _forms(ctx, context)
    try:
        values = forms.values(context, record_id, locale)
    except UnknownRecord:
        raise HTTPException(404, "not_found") from None
    # Which record, never what it says; `ids` says whether full ID numbers were included.
    record(ctx, "form.generate", str(context), record_id, ["ids"] if forms.reveal else None)
    return values
