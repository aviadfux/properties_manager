"""What each role may do (spec §8). Checked on the server for every call — hiding a button is not enough.

First cut for the tables that exist so far. "Assigned clients and properties" for property managers
and operations staff arrives with assignments in Phase 1; until then they see the organization's records.
"""

import enum

from app.db.models import Role


class Permission(enum.StrEnum):
    customers_read = "customers.read"
    customers_write = "customers.write"
    properties_read = "properties.read"
    properties_write = "properties.write"  # also who owns what (ownerships)
    tenants_read = "tenants.read"
    tenants_write = "tenants.write"
    leases_write = "leases.write"
    issues_read = "issues.read"
    issues_write = "issues.write"  # open, edit, move through the statuses, notes, assignment, professional
    # Approve work, or move it past the approval step (spec §7–8: only the Managing Director approves expenses).
    issues_approve = "issues.approve"
    professionals_read = "professionals.read"  # also service areas and cities
    professionals_write = "professionals.write"
    users_read = "users.read"  # the team, for assigning issues
    identifiers_reveal = "identifiers.reveal"  # see a full ID number; written to the audit log
    settings_write = "settings.write"  # the company's details printed on documents (everyone may read them)
    templates_read = "templates.read"  # form templates, and generating forms from records one may read
    templates_write = "templates.write"
    agreements_read = "agreements.read"
    # Create, import and sign management agreements: pricing is the Managing Director's (spec §8).
    agreements_write = "agreements.write"
    # Payment requests, payments, the messages sent about them and the reminder schedule (spec §5).
    payments_read = "payments.read"
    # Create, pause, resume and cancel requests; send messages; record payments; edit the reminder schedule.
    payments_write = "payments.write"
    # A recorded payment counts only once verified (spec §5, §8: receipt verification is finance's and the
    # Managing Director's). Separating who records from who verifies comes with employees (after launch).
    payments_verify = "payments.verify"


P = Permission

READ = frozenset({P.customers_read, P.properties_read, P.tenants_read, P.issues_read, P.professionals_read, P.users_read, P.templates_read})

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.managing_director: frozenset(Permission),
    Role.property_manager: frozenset(
        {
            P.customers_read,
            P.customers_write,
            P.properties_read,
            P.properties_write,
            P.tenants_read,
            P.tenants_write,
            P.leases_write,
            P.identifiers_reveal,
            P.issues_read,
            P.issues_write,
            P.professionals_read,
            P.professionals_write,
            P.users_read,
            P.templates_read,
            P.agreements_read,  # view only (spec §8)
        }
    ),
    # Scheduling and progress updates on requests (spec §8).
    Role.operations: frozenset({*READ, P.issues_write}),
    # Fees decide the charges; finance prepares requests and verifies receipts (spec §8).
    Role.finance: frozenset({*READ, P.identifiers_reveal, P.agreements_read, P.payments_read, P.payments_write, P.payments_verify}),
    Role.accountant: frozenset({*READ, P.payments_read}),  # read-only: charges, receipts, documents
}


def allowed(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
