"""Data-management helpers used by the Settings page."""
from __future__ import annotations

from pathlib import Path

import config
from services import db
from services.backup_service import BackupError, create_backup


def reset_all_data(backup: bool = True) -> Path | None:
    """Delete every task, checklist item and session (settings and presets are kept).

    A backup is written first and the reset is cancelled if that fails, so a
    reset can always be undone by restoring the "before-reset" backup.
    Returns the path of that backup.
    """
    saved = None
    if backup:
        try:
            saved = create_backup("before-reset")
        except BackupError as error:
            raise BackupError(f"Nothing was deleted: the safety backup failed. {error}") from error
    with db.connect() as conn:
        conn.execute("DELETE FROM subtasks")
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('tasks','sessions','subtasks')")
    return saved


def data_folder() -> str:
    return str(config.DB_PATH.parent)


def backup_folder() -> str:
    return str(config.backup_dir())
