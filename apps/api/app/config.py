"""Settings, read from the environment, or from a local file: .env in development, the file named by
PM_ENV_FILE otherwise (.env.real for the real data on this computer, docs/RUNBOOK.md)."""

import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"  # development | test | staging | production

    # The API's own connection: role pm_app, which row-level security applies to.
    database_url: str
    # The table owner, for migrations and the command line only. Never used to serve a request.
    migration_database_url: str | None = None

    # Fernet keys for identifiers (tax IDs) and 2FA secrets; the first one encrypts.
    field_encryption_keys: str
    # Key for the searchable fingerprint of an identifier (duplicate detection without decrypting).
    blind_index_key: str

    session_cookie: str = "pm_session"
    session_idle_minutes: int = 60 * 24  # signed out after a day without use
    session_max_days: int = 14  # and after two weeks in any case

    login_max_failures: int = 5
    login_window_minutes: int = 15

    password_min_length: int = Field(default=12, ge=8)

    # First-run registration from the browser (the first organization and its manager), while the system
    # is empty. On a computer of your own it needs nothing more; on a server it also needs this code, so
    # that whoever finds a fresh deployment first cannot take it over. Unset on a server = turned off.
    first_run_code: str | None = None
    totp_issuer: str = "Property Manager"

    # Email (app/integrations/email.py). Empty backend: "folder" in development, "memory" in tests,
    # "none" on a server until a provider is configured.
    email_backend: str | None = None
    email_folder: str = "var/outbox"  # under apps/api; git-ignored
    email_from: str = "no-reply@example.com"  # the sending address; the organization's name is shown as the sender

    # The built manager app (apps/admin/dist). When set, the API serves it too, so one process on one
    # address runs the whole system (the real data on this computer). Empty in development: Vite serves it.
    admin_dist: str | None = None

    # Backups (app/backup.py): the folder, outside the repository, and the database's Docker container.
    backup_dir: str | None = None
    backup_keep: int = Field(default=30, ge=1)
    db_container: str = "pm-real-db-1"

    # Text recognition for scanned PDF files (app/ocr.py): Tesseract on this computer. Empty: found on the PATH
    # or in its usual Windows folder. Without it, scanned files get a message saying so.
    ocr_command: str | None = None
    ocr_languages: str = "heb+eng"

    # Who answers the feedback sent from the app (app/routers/feedback.py): sign-in emails, separated by
    # commas. They must also be members of the organization; they see all its feedback and set its status.
    support_emails: str = ""

    # Behind the host's proxy (docs/HOSTING.md) every request comes from the proxy's address; the visitor's
    # is the first one in X-Forwarded-For. Only for the sign-in limits. Never set it without such a proxy:
    # anyone could then choose the address they are counted under.
    trust_forwarded_for: bool = False

    @property
    def support(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.support_emails.split(",") if e.strip())

    @property
    def is_local(self) -> bool:
        return self.environment in ("development", "test")

    @property
    def first_run_code_required(self) -> bool:
        return not self.is_local

    @property
    def cookie_secure(self) -> bool:
        # Browsers send Secure cookies only over HTTPS; local development runs on http://localhost.
        return not self.is_local


@lru_cache
def get_settings() -> Settings:
    return Settings(_env_file=os.environ.get("PM_ENV_FILE", ".env"))  # type: ignore[call-arg]
