"""Single entry point to the SQLite database.

Before v2 every service opened ``database/focusflow.db`` relative to the
current working directory and several of them re-created the ``sessions``
table with *different* schemas.  All of that is now centralised here:

* ``connect()``  – context manager (commit on success, rollback on error)
* ``init_db()``  – creates every table and migrates older databases in place

Schema versions (``PRAGMA user_version``):

* 0 – FocusFlow 1.x and 2.0.0 databases (never stamped)
* 3 – FocusFlow 2.1: task notes / recurrence, subtasks, presets, more settings

Before an existing database is migrated, a copy is written to the backup
folder, so an upgrade can never be the thing that loses someone's data.  A
database written by a *newer* FocusFlow is refused rather than modified.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

import config

SCHEMA_VERSION = 3


class DatabaseTooNewError(RuntimeError):
    """The database was written by a newer FocusFlow than this one."""

_SCHEMA = {
    "tasks": """
        CREATE TABLE IF NOT EXISTS tasks(
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            title        TEXT NOT NULL,
            category     TEXT,
            priority     TEXT,
            due_date     TEXT,
            completed    INTEGER DEFAULT 0,
            pomodoros    INTEGER DEFAULT 0
        )""",
    "sessions": """
        CREATE TABLE IF NOT EXISTS sessions(
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            completed_at TEXT,
            minutes      INTEGER,
            session_type TEXT DEFAULT 'Work'
        )""",
    "settings": """
        CREATE TABLE IF NOT EXISTS settings(
            id               INTEGER PRIMARY KEY,
            work_minutes     INTEGER,
            short_break      INTEGER,
            long_break       INTEGER,
            long_break_every INTEGER,
            notifications    INTEGER DEFAULT 1,
            sounds           INTEGER DEFAULT 1
        )""",
    "subtasks": """
        CREATE TABLE IF NOT EXISTS subtasks(
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id   INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            title     TEXT NOT NULL,
            done      INTEGER DEFAULT 0,
            position  INTEGER DEFAULT 0
        )""",
    "presets": """
        CREATE TABLE IF NOT EXISTS presets(
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            name             TEXT NOT NULL UNIQUE,
            work_minutes     INTEGER NOT NULL,
            short_break      INTEGER NOT NULL,
            long_break       INTEGER NOT NULL,
            long_break_every INTEGER NOT NULL
        )""",
}

# Columns added after v1.0.  (table -> {column: DDL fragment})
_MIGRATIONS = {
    "tasks": {
        "pomodoros": "INTEGER DEFAULT 0",
        "created_at": "TEXT",
        "completed_at": "TEXT",
        "notes": "TEXT DEFAULT ''",
        "recurrence": "TEXT DEFAULT ''",
    },
    "sessions": {
        "session_type": "TEXT DEFAULT 'Work'",
        "task_id": "INTEGER",
    },
    "settings": {
        "notifications": "INTEGER DEFAULT 1",
        "sounds": "INTEGER DEFAULT 1",
        "theme": "TEXT DEFAULT 'Dark'",
        "auto_start": "INTEGER DEFAULT 1",
        "daily_goal": "INTEGER DEFAULT 4",
        "animations": "INTEGER DEFAULT 1",
        "cursor_fx": "INTEGER DEFAULT 1",
        "weekly_goal": "INTEGER DEFAULT 20",
        "motivation": "INTEGER DEFAULT 0",
        "sound_choice": "TEXT DEFAULT 'Chime'",
        "motion": "TEXT DEFAULT 'Full'",
        "notify_focus": "INTEGER DEFAULT 1",
        "notify_break": "INTEGER DEFAULT 1",
        "active_preset": "TEXT DEFAULT ''",
        "auto_backup": "INTEGER DEFAULT 1",
    },
}

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_sessions_completed ON sessions(completed_at)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_date)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_task ON sessions(task_id)",
    "CREATE INDEX IF NOT EXISTS idx_subtasks_task ON subtasks(task_id)",
)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open the database; commit on success, roll back on error, always close."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _existing_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _user_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _has_user_data_tables(conn: sqlite3.Connection) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('tasks','sessions') LIMIT 1"
    ).fetchone() is not None


def _snapshot_before_migration(version: int) -> None:
    """Copy the database aside before its schema is changed (best effort)."""
    try:
        folder = config.backup_dir()
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = folder / f"focusflow-pre-migration-v{version}-{stamp}.db"
        source = sqlite3.connect(config.DB_PATH, timeout=10)
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
            source.close()
    except Exception:
        # A failed courtesy copy must not stop the app from starting.
        pass


def init_db() -> None:
    """Create missing tables / columns.  Safe to call any number of times.

    The common case (database already current) costs two tiny queries.
    """
    if config.DB_PATH.exists():
        with connect() as conn:
            version = _user_version(conn)
            if version > SCHEMA_VERSION:
                raise DatabaseTooNewError(
                    f"This database was created by a newer version of FocusFlow "
                    f"(schema {version}; this app understands {SCHEMA_VERSION}). "
                    "Update FocusFlow instead of opening it with this version.")
            if version == SCHEMA_VERSION and _table_exists(conn, "settings") \
                    and conn.execute("SELECT 1 FROM settings WHERE id=1").fetchone():
                return
            has_data = _has_user_data_tables(conn)
        if has_data and version < SCHEMA_VERSION:
            _snapshot_before_migration(version)

    with connect() as conn:
        for ddl in _SCHEMA.values():
            conn.execute(ddl)

        for table, columns in _MIGRATIONS.items():
            have = _existing_columns(conn, table)
            for column, ddl in columns.items():
                if column not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

        # v1 stored the user's settings in a single row with id = 1.
        conn.execute(
            """INSERT OR IGNORE INTO settings
               (id, work_minutes, short_break, long_break, long_break_every,
                notifications, sounds)
               VALUES (1, 25, 5, 15, 4, 1, 1)"""
        )
        # Rows created by an older version get sensible values for new columns.
        conn.execute("UPDATE settings SET theme='Dark' WHERE theme IS NULL")
        for column, default in (("auto_start", 1), ("daily_goal", 4), ("animations", 1),
                                ("cursor_fx", 1), ("weekly_goal", 20), ("motivation", 0),
                                ("sound_choice", "Chime"), ("motion", "Full"),
                                ("notify_focus", 1), ("notify_break", 1), ("active_preset", ""),
                                ("auto_backup", 1)):
            conn.execute(f"UPDATE settings SET {column}=? WHERE {column} IS NULL", (default,))
        conn.execute("UPDATE sessions SET session_type='Work' WHERE session_type IS NULL")
        conn.execute("UPDATE tasks SET notes='' WHERE notes IS NULL")
        conn.execute("UPDATE tasks SET recurrence='' WHERE recurrence IS NULL")

        for statement in _INDEXES:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
