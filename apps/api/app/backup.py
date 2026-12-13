"""Backups of the real database, and a check that a backup can be restored (docs/RUNBOOK.md).

The database runs in Docker, so the PostgreSQL tools inside its container do the work: nothing needs
installing on this computer. A backup is one pg_dump file (custom format, compressed) in a folder
outside the repository; the newest ones are kept. Backups hold personal data: the folder must not be
inside the repository (which is public) and should be on an encrypted disk (BitLocker).

Nothing here prints personal data: only file names, sizes and counts.
"""

import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PREFIX = "pm-"
SUFFIX = ".dump"


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class Target:
    container: str
    database: str
    user: str


def check_folder(folder: Path) -> Path:
    """The backup folder, created if needed; refused inside the repository."""
    folder = folder.expanduser().resolve()
    if folder == REPO or REPO in folder.parents:
        raise BackupError("The backup folder must be outside the repository: backups hold personal data.")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def backup_name(now: datetime) -> str:
    return f"{PREFIX}{now:%Y%m%d-%H%M%S}{SUFFIX}"


def backups(folder: Path) -> list[Path]:
    """This system's backups in the folder, oldest first (the names sort by time)."""
    return sorted(p for p in folder.glob(f"{PREFIX}*{SUFFIX}") if p.is_file())


def to_remove(folder: Path, keep: int) -> list[Path]:
    """The backups beyond the newest `keep`."""
    found = backups(folder)
    return found[: max(len(found) - keep, 0)]


def _docker(args: list[str], **kwargs) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["docker", *args], check=True, **kwargs)  # noqa: S603, S607
    except FileNotFoundError as e:
        raise BackupError("Docker is not available: start Docker Desktop.") from e
    except subprocess.CalledProcessError as e:
        err = e.stderr.decode(errors="replace").strip() if isinstance(e.stderr, bytes) else ""
        raise BackupError(f"docker {args[0]} failed ({e.returncode}). {err[:300]}") from e


def make_backup(target: Target, folder: Path, keep: int, now: datetime) -> Path:
    folder = check_folder(folder)
    file = folder / backup_name(now)
    partial = file.with_suffix(".partial")
    with partial.open("wb") as out:
        _docker(["exec", target.container, "pg_dump", "-U", target.user, "-d", target.database, "-Fc"], stdout=out, stderr=subprocess.PIPE)
    if partial.stat().st_size == 0:
        partial.unlink()
        raise BackupError("The backup came out empty.")
    partial.replace(file)
    for old in to_remove(folder, keep):
        old.unlink()
    return file


CHECK_DB = "pm_restore_check"


def restore_check(target: Target, file: Path) -> dict[str, int]:
    """Restores the backup into a scratch database next to the real one, counts what came back, then drops
    the scratch database. The real database is not touched."""
    if not file.is_file():
        raise BackupError(f"No such backup: {file.name}")
    run = ["exec", target.container]
    feed = ["exec", "-i", target.container]  # stdin goes to the command
    _docker([*run, "dropdb", "-U", target.user, "--if-exists", CHECK_DB], capture_output=True)
    _docker([*run, "createdb", "-U", target.user, CHECK_DB], capture_output=True)
    try:
        with file.open("rb") as data:
            _docker([*feed, "pg_restore", "-U", target.user, "-d", CHECK_DB, "--exit-on-error"], stdin=data, capture_output=True)
        sql = (
            "SELECT (SELECT count(*) FROM information_schema.tables WHERE table_schema='public'),"
            " (SELECT count(*) FROM organizations), (SELECT count(*) FROM customers),"
            " (SELECT count(*) FROM properties)"
        )
        out = _docker([*run, "psql", "-U", target.user, "-d", CHECK_DB, "-tAc", sql], capture_output=True)
        tables, orgs, customers, properties = (int(v) for v in out.stdout.decode().strip().split("|"))
        return {"tables": tables, "organizations": orgs, "customers": customers, "properties": properties}
    finally:
        _docker([*run, "dropdb", "-U", target.user, "--if-exists", CHECK_DB], capture_output=True)
