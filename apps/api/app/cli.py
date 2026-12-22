"""Command line for setting up and administering the system.

    uv run python -m app.cli init-env                 create a local .env with fresh keys
    uv run python -m app.cli setup                    create / update the tables and the API's database role
    uv run python -m app.cli create-org "Name"        add an organization
    uv run python -m app.cli list-orgs                the organizations' ids and names
    uv run python -m app.cli create-user ...          add a user to an organization
    uv run python -m app.cli set-password EMAIL       new password; signs the user out everywhere
    uv run python -m app.cli reset-2fa EMAIL          lost phone: 2FA is set up again at the next sign-in
    uv run python -m app.cli deactivate-user EMAIL    lock a user out immediately
    uv run python -m app.cli seed-demo --org ID       fill an empty organization with the invented demo data
    uv run python -m app.cli run-reminders [--date D] the daily job: prepare reminders, send queued emails
    uv run python -m app.cli init-real-env            create .env.real for the real data on this computer
    uv run python -m app.cli hosted-env               create .env.hosted, the hosted server's settings
    uv run python -m app.cli feedback-summary         feedback items per organization and status (counts only)
    uv run python -m app.cli places-update            Israel's localities and streets, from data.gov.il (public data)
    uv run python -m app.cli backup                   back up the database to BACKUP_DIR
    uv run python -m app.cli restore-check [--file F] restore a backup into a scratch database and count it
    uv run python -m app.cli ocr-check                whether text recognition for scanned PDF files is installed
    uv run python -m app.cli pdf-check FILE           what the reader sees in a PDF file (counts only, no text)

The real data on this computer uses .env.real: run the commands with PM_ENV_FILE=.env.real
(docs/RUNBOOK.md).

These commands connect as the database owner, except run-reminders, which runs as the API's role
(row-level security applies) — it is what the worker runs once a day.
"""

import argparse
import getpass
import secrets
import sys
import uuid
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

API_DIR = Path(__file__).resolve().parent.parent


def generate_keys() -> dict[str, str]:
    return {"FIELD_ENCRYPTION_KEYS": Fernet.generate_key().decode(), "BLIND_INDEX_KEY": secrets.token_urlsafe(32)}


def cmd_generate_keys(args: argparse.Namespace) -> None:
    for name, value in generate_keys().items():
        print(f"{name}={value}")


def cmd_init_env(args: argparse.Namespace) -> None:
    env = API_DIR / ".env"
    if env.exists():
        sys.exit(".env already exists; it was not changed.")
    lines = []
    keys = generate_keys()
    for line in (API_DIR / ".env.example").read_text().splitlines():
        name = line.split("=", 1)[0]
        lines.append(f"{name}={keys[name]}" if name in keys else line)
    env.write_text("\n".join(lines) + "\n")
    env.chmod(0o600)
    print("Created .env with new keys. Keep it private; it is not committed.")


def cmd_init_real_env(args: argparse.Namespace) -> None:
    """The settings for the real data on this computer: its own database (compose.real.yaml), new keys and
    passwords, the built app served by the API, email off (reminders go by WhatsApp), backups outside the repo."""
    env = API_DIR / ".env.real"
    if env.exists():
        sys.exit(".env.real already exists; it was not changed. Its keys decrypt the data: never replace them.")
    owner_pw, app_pw = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    backup_dir = Path(args.backup_dir) if args.backup_dir else Path.home() / "PropertyManagerBackups"
    lines = [
        "# The real data on this computer (docs/RUNBOOK.md). Private: never commit, share or paste it.",
        "# Keep a copy somewhere safe (a password manager): without these keys the encrypted fields cannot be read,",
        "# and a backup is of no use without them.",
        "ENVIRONMENT=production",
        f"REAL_DB_OWNER_PASSWORD={owner_pw}",
        f"MIGRATION_DATABASE_URL=postgresql+psycopg://pm_owner:{owner_pw}@127.0.0.1:5433/pm",
        f"DATABASE_URL=postgresql+psycopg://pm_app:{app_pw}@127.0.0.1:5433/pm",
        *(f"{k}={v}" for k, v in generate_keys().items()),
        f"FIRST_RUN_CODE={secrets.token_hex(4)}",
        "EMAIL_BACKEND=none",
        f"ADMIN_DIST={(API_DIR.parent / 'admin' / 'dist').as_posix()}",
        f"BACKUP_DIR={backup_dir.as_posix()}",
        "DB_CONTAINER=pm-real-db-1",
    ]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)
    print("Created .env.real with new keys and passwords. Keep a copy somewhere safe; it is not committed.")


def _keys_from(file: Path) -> dict[str, str]:
    """The two keys of an existing settings file: data restored from there is readable only with its keys."""
    found = {}
    for line in file.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() in ("FIELD_ENCRYPTION_KEYS", "BLIND_INDEX_KEY") and value.strip():
            found[name.strip()] = value.strip()
    if len(found) != 2:
        sys.exit(f"{file.name} does not have both FIELD_ENCRYPTION_KEYS and BLIND_INDEX_KEY.")
    return found


def hosted_settings(owner_url: str, *, keys: dict[str, str], support_email: str | None) -> list[str]:
    """The hosted server's settings (docs/HOSTING.md), from the database owner's connection string."""
    from sqlalchemy.exc import ArgumentError

    from app.db.rls import APP_ROLE

    try:
        url = make_url(owner_url.strip())
    except ArgumentError:
        raise ValueError("expected a connection string like postgresql://user:password@host/database") from None
    if url.drivername in ("postgres", "postgresql"):
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg" or not (url.host and url.username and url.password and url.database):
        raise ValueError("expected a connection string like postgresql://user:password@host/database")
    if url.username == APP_ROLE:
        raise ValueError(f"this is {APP_ROLE}'s connection string: give the owner's")
    # Neon's pooled address shares connections between sessions; the direct one is used (docs/HOSTING.md).
    url = url.set(host=url.host.replace("-pooler.", ".", 1))
    if "sslmode" not in url.query:
        url = url.update_query_dict({"sslmode": "require"})
    app_url = url.set(username=APP_ROLE, password=secrets.token_urlsafe(32))
    lines = [
        "ENVIRONMENT=production",
        f"MIGRATION_DATABASE_URL={url.render_as_string(hide_password=False)}",
        f"DATABASE_URL={app_url.render_as_string(hide_password=False)}",
        *(f"{k}={v}" for k, v in keys.items()),
        f"FIRST_RUN_CODE={secrets.token_hex(4)}",
        "EMAIL_BACKEND=none",
        "TRUST_FORWARDED_FOR=true",
    ]
    if support_email:
        lines.append(f"SUPPORT_EMAILS={support_email.strip().lower()}")
    return lines


def cmd_hosted_env(args: argparse.Namespace) -> None:
    """Writes .env.hosted: the settings to paste into the host's dashboard (docs/HOSTING.md). The connection
    string is asked for without showing it, so it stays out of the terminal's history."""
    target = API_DIR / ".env.hosted"
    if target.exists():
        sys.exit(".env.hosted already exists; it was not changed. Its keys decrypt the hosted data: never replace them.")
    keys = _keys_from(Path(args.keys_from)) if args.keys_from else generate_keys()
    owner_url = getpass.getpass("The database owner's connection string (from the Neon dashboard; not shown): ")
    try:
        lines = hosted_settings(owner_url, keys=keys, support_email=args.support_email)
    except ValueError as e:
        sys.exit(f"Not changed: {e}.")
    header = [
        "# The hosted server's settings (docs/HOSTING.md). Private: never commit, share or paste it into a chat.",
        "# Copy the values into the host's environment settings and keep a copy in the password manager: without",
        "# these keys the encrypted fields cannot be read. Commands for the hosted data use it (PM_ENV_FILE).",
    ]
    target.write_text("\n".join(header + lines) + "\n", encoding="utf-8")
    target.chmod(0o600)
    print("Created .env.hosted. Copy its values into the host and keep a copy in the password manager; it is not committed.")


def cmd_feedback_summary(args: argparse.Namespace) -> None:
    """How many feedback items each organization has, by status: counts only, never what they say."""
    from app.db.models import Feedback, Organization

    with _owner_session() as db:
        rows = db.execute(
            select(Organization.name, Feedback.kind, Feedback.status, func.count())
            .join(Feedback, Feedback.organization_id == Organization.id)
            .group_by(Organization.name, Feedback.kind, Feedback.status)
            .order_by(Organization.name, Feedback.kind, Feedback.status)
        ).all()
    if not rows:
        print("No feedback yet.")
    for org, kind, status, count in rows:
        print(f"{org}: {kind} {status}: {count}")


def cmd_places_update(args: argparse.Namespace) -> None:
    """Downloads Israel's localities and streets (public data, data.gov.il) into app/redaction/places.json."""
    from app.redaction import places

    data = places.build()
    places.write(data)
    print(f"Localities: {len(data['localities'])}; streets: {sum(map(len, data['streets'].values()))}. Commit app/redaction/places.json.")


def cmd_ocr_check(args: argparse.Namespace) -> None:
    from app.ocr import status

    st = status()
    if not st.command:
        sys.exit("Tesseract was not found. Install it (docs/RUNBOOK.md), or set OCR_COMMAND to tesseract.exe.")
    print(f"Tesseract: {st.command}")
    print(f"Version: {st.version or 'did not start'}")
    print(f"Languages: {', '.join(st.languages) or 'none'}")
    if not st.ready:
        sys.exit(f"Missing languages: {', '.join(st.missing)}. Add them to Tesseract's tessdata folder (docs/RUNBOOK.md).")
    print("Ready: scanned PDF files will be read. Restart the API if it was running while you installed it.")


def cmd_pdf_check(args: argparse.Namespace) -> None:
    """Prints counts and where reading fails, never the file's text, so the output can be shared for help."""
    from app.core.documents import DocumentError, read_document_text
    from app.core.pdf import diagnose
    from app.ocr import recognizer

    data = Path(args.file).read_bytes()
    for line in diagnose(data):
        print(line)
    try:
        read = read_document_text(data, "file.pdf", recognizer())
        print(f"Result: read {len(read.text):,} characters; recognized pages {read.recognized_pages}, unread pages {read.unread_pages}")
    except DocumentError as e:
        print(f"Result: {e.problem}")


def _backup_target():
    from app.backup import Target
    from app.config import get_settings

    settings = get_settings()
    url = make_url(settings.migration_database_url or "")
    if not url.database or not url.username:
        sys.exit("MIGRATION_DATABASE_URL is not set.")
    return Target(container=settings.db_container, database=url.database, user=url.username)


def cmd_backup(args: argparse.Namespace) -> None:
    from datetime import datetime

    from app.backup import BackupError, make_backup
    from app.config import get_settings

    settings = get_settings()
    if not settings.backup_dir:
        sys.exit("BACKUP_DIR is not set.")
    try:
        file = make_backup(_backup_target(), Path(settings.backup_dir), settings.backup_keep, datetime.now())
    except BackupError as e:
        sys.exit(str(e))
    print(f"Backup written: {file.name} ({file.stat().st_size // 1024} KB).")


def cmd_restore_check(args: argparse.Namespace) -> None:
    from app.backup import BackupError, backups, restore_check
    from app.config import get_settings

    settings = get_settings()
    if args.file:
        file = Path(args.file)
    else:
        found = backups(Path(settings.backup_dir)) if settings.backup_dir else []
        if not found:
            sys.exit("No backup found in BACKUP_DIR.")
        file = found[-1]
    try:
        counts = restore_check(_backup_target(), file)
    except BackupError as e:
        sys.exit(str(e))
    print(f"Restore check passed for {file.name}: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + ".")


def cmd_setup(args: argparse.Namespace) -> None:
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings
    from app.db.rls import APP_ROLE
    from app.db.session import owner_engine

    command.upgrade(Config(str(API_DIR / "alembic.ini")), "head")

    # The API signs in to the database as pm_app, with the password from DATABASE_URL.
    url = make_url(get_settings().database_url)
    if url.username != APP_ROLE:
        sys.exit(f"DATABASE_URL must connect as {APP_ROLE}, not as {url.username}.")
    with owner_engine().begin() as conn:
        # ALTER ROLE takes no bound parameters; the server quotes the value for us.
        quoted = conn.execute(text("SELECT quote_literal(:p)"), {"p": url.password or ""}).scalar_one()
        conn.execute(text(f"ALTER ROLE {APP_ROLE} LOGIN PASSWORD {quoted}"))  # noqa: S608
    print("Database is up to date.")


def _owner_session() -> Session:
    from app.db.session import owner_engine

    return Session(owner_engine())


def _user(db: Session, email: str):
    from app.db.models import User

    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user:
        sys.exit("No such user.")
    return user


def _ask_password() -> str:
    from app.config import get_settings

    password = getpass.getpass("Password: ")
    if len(password) < get_settings().password_min_length:
        sys.exit(f"The password must have at least {get_settings().password_min_length} characters.")
    if password != getpass.getpass("Again: "):
        sys.exit("The passwords are different.")
    return password


def cmd_create_org(args: argparse.Namespace) -> None:
    from app.db.models import Organization

    with _owner_session() as db, db.begin():
        org = Organization(name=args.name)
        db.add(org)
        db.flush()
        print(f"Organization created: {org.id}")


def cmd_list_orgs(args: argparse.Namespace) -> None:
    """The organizations' ids and names, for create-user."""
    from app.db.models import Organization

    with _owner_session() as db:
        for org in db.scalars(select(Organization).order_by(Organization.created_at)):
            print(f"{org.id}  {org.name}")


def cmd_create_user(args: argparse.Namespace) -> None:
    from app.db.models import Membership, Organization, Role, User
    from app.security.passwords import hash_password

    with _owner_session() as db, db.begin():
        org = db.get(Organization, uuid.UUID(args.org))
        if not org:
            sys.exit("No such organization.")
        user = User(email=args.email.strip().lower(), name=args.name, password_hash=hash_password(_ask_password()))
        db.add(user)
        db.flush()
        db.add(Membership(organization_id=org.id, user_id=user.id, role=Role(args.role)))
    print("User created. They set up 2FA at their first sign-in.")


def cmd_set_password(args: argparse.Namespace) -> None:
    from app.auth.service import revoke_all_sessions
    from app.security.passwords import hash_password

    with _owner_session() as db, db.begin():
        user = _user(db, args.email)
        user.password_hash = hash_password(_ask_password())
        revoke_all_sessions(db, user.id)
    print("Password changed; the user is signed out everywhere.")


def cmd_reset_2fa(args: argparse.Namespace) -> None:
    from app.auth.service import revoke_all_sessions

    with _owner_session() as db, db.begin():
        user = _user(db, args.email)
        user.totp_enabled, user.totp_secret, user.totp_last_step = False, None, None
        revoke_all_sessions(db, user.id)
    print("2FA reset; the user sets it up again at the next sign-in.")


def cmd_deactivate_user(args: argparse.Namespace) -> None:
    from app.auth.service import revoke_all_sessions

    with _owner_session() as db, db.begin():
        user = _user(db, args.email)
        user.active = False
        revoke_all_sessions(db, user.id)
    print("User deactivated and signed out.")


def cmd_seed_demo(args: argparse.Namespace) -> None:
    from app import clock
    from app.config import get_settings
    from app.demo.seed import seed_demo, seed_messages

    if not get_settings().is_local:
        sys.exit("Demo data is for development databases only.")
    with _owner_session() as db, db.begin():
        try:
            seed_demo(db, uuid.UUID(args.org), clock.today())
        except ValueError as e:
            sys.exit(str(e))
    seed_messages(uuid.UUID(args.org), clock.today())
    print("Demo data added.")


def cmd_run_reminders(args: argparse.Namespace) -> None:
    from datetime import date

    from app.config import get_settings
    from app.messaging import run_daily

    if args.date and not get_settings().is_local:
        sys.exit("--date is for development: on a server the job runs for today.")
    results = run_daily(date.fromisoformat(args.date) if args.date else None)
    prepared, sent, failed = (sum(r[i] for r in results.values()) for i in range(3))
    # Counts only: never who the messages went to.
    print(f"Organizations: {len(results)}; messages prepared: {prepared}; emails sent: {sent}; failed: {failed}.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(required=True)
    sub.add_parser("generate-keys").set_defaults(run=cmd_generate_keys)
    sub.add_parser("init-env").set_defaults(run=cmd_init_env)
    sub.add_parser("setup").set_defaults(run=cmd_setup)
    p = sub.add_parser("create-org")
    p.add_argument("name")
    p.set_defaults(run=cmd_create_org)
    p = sub.add_parser("seed-demo")
    p.add_argument("--org", required=True, help="organization id (an empty one)")
    p.set_defaults(run=cmd_seed_demo)
    p = sub.add_parser("init-real-env")
    p.add_argument("--backup-dir", help="where backups go; outside the repository (default: ~/PropertyManagerBackups)")
    p.set_defaults(run=cmd_init_real_env)
    p = sub.add_parser("hosted-env")
    p.add_argument("--keys-from", help="take the encryption keys from this settings file (to move its data there later)")
    p.add_argument("--support-email", help="your sign-in email: you answer the feedback")
    p.set_defaults(run=cmd_hosted_env)
    sub.add_parser("feedback-summary").set_defaults(run=cmd_feedback_summary)
    sub.add_parser("list-orgs").set_defaults(run=cmd_list_orgs)
    sub.add_parser("backup").set_defaults(run=cmd_backup)
    sub.add_parser("ocr-check").set_defaults(run=cmd_ocr_check)
    sub.add_parser("places-update").set_defaults(run=cmd_places_update)
    p = sub.add_parser("pdf-check")
    p.add_argument("file")
    p.set_defaults(run=cmd_pdf_check)
    p = sub.add_parser("restore-check")
    p.add_argument("--file", help="the backup to check (default: the newest in BACKUP_DIR)")
    p.set_defaults(run=cmd_restore_check)
    p = sub.add_parser("run-reminders")
    p.add_argument("--date", help="run as if today were this day (YYYY-MM-DD; development only)")
    p.set_defaults(run=cmd_run_reminders)
    p = sub.add_parser("create-user")
    p.add_argument("--org", required=True, help="organization id")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--role", default="managing_director")
    p.set_defaults(run=cmd_create_user)
    for name, run in (("set-password", cmd_set_password), ("reset-2fa", cmd_reset_2fa), ("deactivate-user", cmd_deactivate_user)):
        p = sub.add_parser(name)
        p.add_argument("email")
        p.set_defaults(run=run)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
