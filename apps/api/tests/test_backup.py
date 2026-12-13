"""Backups (app/backup.py): the folder rule and which old backups go. The Docker part was checked by hand
against the development database (docs/RUNBOOK.md has the commands)."""

from datetime import datetime

import pytest

from app.backup import REPO, BackupError, backup_name, backups, check_folder, to_remove


def test_backup_folder_must_be_outside_the_repository(tmp_path):
    for inside in (REPO, REPO / "apps" / "api" / "var" / "backups"):
        with pytest.raises(BackupError, match="outside the repository"):
            check_folder(inside)
    assert check_folder(tmp_path / "backups").is_dir()


def test_names_sort_by_time():
    a, b = backup_name(datetime(2026, 12, 9, 23, 0)), backup_name(datetime(2026, 12, 10, 2, 0))
    assert a == "pm-20261209-230000.dump" and a < b


def test_only_the_newest_are_kept_and_other_files_are_left_alone(tmp_path):
    names = [backup_name(datetime(2026, 12, d, 2, 0)) for d in range(1, 6)]
    for n in names:
        (tmp_path / n).write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("mine")
    (tmp_path / "pm-20261206-020000.partial").write_bytes(b"x")  # an unfinished backup is not counted
    assert [p.name for p in backups(tmp_path)] == names
    assert [p.name for p in to_remove(tmp_path, keep=3)] == names[:2]
    assert to_remove(tmp_path, keep=10) == []
