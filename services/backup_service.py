"""Backup, restore, and JSON export / import of the FocusFlow database.

Safety rules this module follows:

* Nothing here ever edits the live database in place when restoring.  A
  restore builds a verified, migrated copy next to it and swaps it in with
  one atomic ``os.replace``; if anything goes wrong the original is untouched.
* Before any restore or import a safety copy of the current data is written
  to the backup folder.  If that copy cannot be made, the operation stops.
* JSON import is additive: it never deletes or overwrites existing rows.
* Every failure raises :class:`BackupError` with a message that is fit to show
  to the user as-is.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

import config
from services import db

EXPORT_FORMAT = "focusflow-export"
EXPORT_VERSION = 1
MAX_IMPORT_BYTES = 50 * 1024 * 1024
MAX_IMPORT_ROWS = 200_000

# What a database must contain to be accepted (v1 databases have exactly this).
_REQUIRED_COLUMNS = {
    "tasks": {"id", "title", "category", "priority", "due_date", "completed"},
    "sessions": {"id", "completed_at", "minutes"},
    "settings": {"id", "work_minutes", "short_break", "long_break", "long_break_every"},
}


class BackupError(Exception):
    """A backup, restore or import problem, worded for the person using the app."""


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    kind: str            # manual / auto / before-restore / before-import / before-reset / pre-migration…
    modified: datetime
    size: int

    @property
    def name(self) -> str:
        return self.path.name


@dataclass(frozen=True)
class Validation:
    ok: bool
    error: str = ""
    tasks: int = 0
    sessions: int = 0
    schema_version: int = 0


@dataclass(frozen=True)
class RestoreResult:
    tasks: int
    sessions: int
    safety_backup: Path | None


@dataclass(frozen=True)
class ImportResult:
    tasks: int
    subtasks: int
    sessions: int
    presets: int
    skipped: int
    safety_backup: Path | None


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _unique(folder: Path, stem: str) -> Path:
    path = folder / f"{stem}.db"
    counter = 2
    while path.exists():
        path = folder / f"{stem}-{counter}.db"
        counter += 1
    return path


def _copy_database(source: Path, target: Path) -> None:
    """Consistent copy using SQLite's online backup API (safe while in use)."""
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True, timeout=10)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


@contextmanager
def _pointing_at(path: Path) -> Iterator[None]:
    """Temporarily aim the db layer at another file (used to migrate a copy)."""
    original = config.DB_PATH
    config.DB_PATH = path
    try:
        yield
    finally:
        config.DB_PATH = original


def _live_has_data() -> bool:
    if not config.DB_PATH.exists() or config.DB_PATH.stat().st_size == 0:
        return False
    try:
        with db.connect() as conn:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
                       for t in ("tasks", "sessions") if t in names)
    except sqlite3.Error:
        return True        # unreadable but present: treat as precious and back it up if we can


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def validate_database(path: str | Path) -> Validation:
    """Check that *path* is a healthy FocusFlow database this version can open."""
    path = Path(path)
    if not path.is_file():
        return Validation(False, "That file doesn't exist.")
    if path.stat().st_size == 0:
        return Validation(False, "That file is empty.")
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error as error:
        return Validation(False, f"Couldn't open that file: {error}")
    try:
        try:
            check = conn.execute("PRAGMA integrity_check").fetchall()
        except sqlite3.DatabaseError:
            return Validation(False, "That file isn't a SQLite database, or it is damaged.")
        if check != [("ok",)]:
            return Validation(False, "The database failed its integrity check, so it can't be trusted.")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, needed in _REQUIRED_COLUMNS.items():
            if table not in tables:
                return Validation(False, f"This doesn't look like a FocusFlow database (no “{table}” table).")
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            missing = needed - have
            if missing:
                return Validation(False, f"The “{table}” table is missing: {', '.join(sorted(missing))}.")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > db.SCHEMA_VERSION:
            return Validation(False, "This backup was made by a newer version of FocusFlow. "
                                     "Update the app before restoring it.", schema_version=version)
        tasks = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        return Validation(True, "", tasks, sessions, version)
    except sqlite3.Error as error:
        return Validation(False, f"The database couldn't be read: {error}")
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Backups
# --------------------------------------------------------------------------

def create_backup(kind: str = "manual", destination: str | Path | None = None) -> Path:
    """Write a verified copy of the live database and return its path.

    *destination* may be a folder (a timestamped name is chosen) or a full
    ``.db`` path; by default the copy goes to the standard backup folder.
    """
    db.init_db()
    safe_kind = re.sub(r"[^a-z0-9-]+", "-", kind.lower()).strip("-") or "manual"
    if destination is None:
        folder, target = config.backup_dir(), None
    else:
        destination = Path(destination)
        if destination.suffix.lower() == ".db" and not destination.is_dir():
            folder, target = destination.parent, destination
        else:
            folder, target = destination, None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if target is None:
            target = _unique(folder, f"focusflow-{safe_kind}-{_stamp()}")
        elif target.exists():
            raise BackupError("A file with that name already exists. Choose a new name; "
                              "FocusFlow won't overwrite it.")
        _copy_database(config.DB_PATH, target)
    except BackupError:
        raise
    except (OSError, sqlite3.Error) as error:
        raise BackupError(f"The backup couldn't be written: {getattr(error, 'strerror', None) or error}") from error
    result = validate_database(target)
    if not result.ok:
        try:
            target.unlink()
        except OSError:
            pass
        raise BackupError(f"The backup was written but failed verification ({result.error}) and was removed.")
    return target


def list_backups() -> list[BackupInfo]:
    """Backups in the standard folder, newest first."""
    folder = config.backup_dir()
    if not folder.is_dir():
        return []
    found = []
    for path in folder.glob("focusflow-*.db"):
        try:
            stat = path.stat()
        except OSError:
            continue
        match = re.match(r"focusflow-(.+?)-\d{8}-\d{6}", path.stem)
        found.append(BackupInfo(path, match.group(1) if match else "backup",
                                datetime.fromtimestamp(stat.st_mtime), stat.st_size))
    return sorted(found, key=lambda b: b.modified, reverse=True)


def auto_backup_if_due(keep: int = 7, max_age_hours: float = 24.0, now: datetime | None = None) -> Path | None:
    """Make a rolling automatic backup at most once per ``max_age_hours``.

    Only ``auto`` backups are ever pruned (down to the newest ``keep``);
    manual and safety copies are never deleted by the app.
    """
    now = now or datetime.now()
    try:
        from services.settings_service import get_settings
        if not get_settings()["auto_backup"] or not _live_has_data():
            return None
        autos = [b for b in list_backups() if b.kind == "auto"]
        if autos and (now - autos[0].modified).total_seconds() < max_age_hours * 3600:
            return None
        path = create_backup("auto")
        for old in [b for b in list_backups() if b.kind == "auto"][keep:]:
            try:
                old.path.unlink()
            except OSError:
                pass
        return path
    except Exception:
        return None            # a courtesy backup must never stop the app from starting


# --------------------------------------------------------------------------
# Restore
# --------------------------------------------------------------------------

def restore_backup(path: str | Path) -> RestoreResult:
    """Replace the live database with the one at *path*, safely.

    1. validate the file, 2. save the current data aside, 3. build a migrated
    copy of the chosen file, 4. verify it, 5. swap it in atomically.
    """
    path = Path(path)
    check = validate_database(path)
    if not check.ok:
        raise BackupError(check.error)
    try:
        if path.resolve() == config.DB_PATH.resolve():
            raise BackupError("That is the database FocusFlow is already using.")
    except OSError:
        pass

    safety = None
    if _live_has_data():
        try:
            safety = create_backup("before-restore")
        except BackupError as error:
            raise BackupError(f"Restore cancelled: the safety copy of your current data "
                              f"couldn't be made. {error}") from error

    staging = config.DB_PATH.with_name(config.DB_PATH.name + ".restoring")
    try:
        config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        if staging.exists():
            staging.unlink()
        _copy_database(path, staging)
        with _pointing_at(staging):
            db.init_db()                           # bring older (1.x / 2.0) data up to the current schema
        verified = validate_database(staging)
        if not verified.ok:
            raise BackupError(f"The restored data failed verification: {verified.error}")
        os.replace(staging, config.DB_PATH)        # atomic: all of the new data, or none of it
    except BackupError:
        raise
    except db.DatabaseTooNewError as error:
        raise BackupError(str(error)) from error
    except (OSError, sqlite3.Error) as error:
        where = f" Your data is unchanged; a safety copy is at {safety}." if safety else " Your data is unchanged."
        raise BackupError(f"The restore failed ({getattr(error, 'strerror', None) or error}).{where}") from error
    finally:
        if staging.exists():
            try:
                staging.unlink()
            except OSError:
                pass
    return RestoreResult(verified.tasks, verified.sessions, safety)


# --------------------------------------------------------------------------
# JSON export / import
# --------------------------------------------------------------------------

_TASK_FIELDS = ("id", "title", "category", "priority", "due_date", "completed", "pomodoros",
                "created_at", "completed_at", "notes", "recurrence")
_SESSION_FIELDS = ("completed_at", "minutes", "session_type", "task_id")
_SUBTASK_FIELDS = ("task_id", "title", "done", "position")
_PRESET_FIELDS = ("name", "work_minutes", "short_break", "long_break", "long_break_every")


def _rows(conn: sqlite3.Connection, table: str, fields) -> list[dict]:
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    cols = [f for f in fields if f in have]
    cursor = conn.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY 1" if table != "sessions"
                          else f"SELECT {', '.join(cols)} FROM {table} ORDER BY id")
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def export_json(path: str | Path) -> dict[str, int]:
    """Write all user data to a portable JSON file; returns row counts."""
    db.init_db()
    from services.settings_service import get_settings
    with db.connect() as conn:
        data = {
            "format": EXPORT_FORMAT,
            "format_version": EXPORT_VERSION,
            "app_version": config.APP_VERSION,
            "schema_version": db.SCHEMA_VERSION,
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "tasks": _rows(conn, "tasks", _TASK_FIELDS),
            "subtasks": _rows(conn, "subtasks", _SUBTASK_FIELDS),
            "sessions": _rows(conn, "sessions", _SESSION_FIELDS),
            "presets": _rows(conn, "presets", _PRESET_FIELDS),
            "settings": get_settings(),
        }
    path = Path(path)
    try:
        # Write beside the target, then rename, so a failed export never leaves half a file.
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except OSError as error:
        raise BackupError(f"The export couldn't be written: {error.strerror or error}") from error
    return {k: len(data[k]) for k in ("tasks", "subtasks", "sessions", "presets")}


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$")


def _text(row: dict, key: str, label: str, limit: int, required: bool = False) -> str:
    value = row.get(key)
    if value is None or value == "":
        if required:
            raise BackupError(f"{label}: “{key}” is missing.")
        return ""
    if not isinstance(value, str):
        raise BackupError(f"{label}: “{key}” should be text.")
    if len(value) > limit:
        raise BackupError(f"{label}: “{key}” is too long.")
    return value


def _int(row: dict, key: str, label: str, low: int, high: int, default: int | None = None) -> int:
    value = row.get(key, default)
    if value is None:
        raise BackupError(f"{label}: “{key}” is missing.")
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise BackupError(f"{label}: “{key}” should be a whole number from {low} to {high}.")
    return value


def _parse_export(path: Path) -> dict:
    try:
        if path.stat().st_size > MAX_IMPORT_BYTES:
            raise BackupError("That file is too large to be a FocusFlow export.")
        data = json.loads(path.read_text(encoding="utf-8"))
    except BackupError:
        raise
    except (OSError, UnicodeDecodeError) as error:
        raise BackupError(f"Couldn't read that file: {getattr(error, 'strerror', None) or error}") from error
    except json.JSONDecodeError:
        raise BackupError("That file isn't valid JSON.") from None
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise BackupError("That isn't a FocusFlow export file.")
    if not isinstance(data.get("format_version"), int) or data["format_version"] > EXPORT_VERSION:
        raise BackupError("That export was made by a newer version of FocusFlow.")
    total = 0
    for key in ("tasks", "subtasks", "sessions", "presets"):
        rows = data.get(key, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise BackupError(f"The “{key}” section of the export is damaged.")
        total += len(rows)
        data[key] = rows
    if total > MAX_IMPORT_ROWS:
        raise BackupError("That export has too many rows to import safely.")

    for i, row in enumerate(data["tasks"], 1):
        label = f"Task {i}"
        _int(row, "id", label, 1, 2**62)
        _text(row, "title", label, 500, required=True)
        _text(row, "category", label, 60)
        _text(row, "priority", label, 20)
        due = _text(row, "due_date", label, 10)
        if due and not _DATE.match(due):
            raise BackupError(f"{label}: the due date isn't a valid date.")
        _int(row, "completed", label, 0, 1, 0)
        _int(row, "pomodoros", label, 0, 10**6, 0)
        _text(row, "notes", label, 20_000)
        _text(row, "recurrence", label, 20)
    for i, row in enumerate(data["sessions"], 1):
        label = f"Session {i}"
        stamp = _text(row, "completed_at", label, 19, required=True)
        if not _STAMP.match(stamp):
            raise BackupError(f"{label}: the date and time aren't valid.")
        _int(row, "minutes", label, 0, 24 * 60)
        _text(row, "session_type", label, 20)
    for i, row in enumerate(data["subtasks"], 1):
        label = f"Checklist item {i}"
        _int(row, "task_id", label, 1, 2**62)
        _text(row, "title", label, 500, required=True)
        _int(row, "done", label, 0, 1, 0)
    for i, row in enumerate(data["presets"], 1):
        label = f"Preset {i}"
        _text(row, "name", label, 60, required=True)
        for key in ("work_minutes", "short_break", "long_break", "long_break_every"):
            _int(row, key, label, 1, 1000)
    return data


def import_json(path: str | Path) -> ImportResult:
    """Add the contents of a FocusFlow JSON export to the current data.

    Existing rows are never changed or removed.  Rows that are already present
    (same task title/category/due date/created time, same session time/length)
    are skipped, so importing the same file twice is harmless.  The file is
    validated completely before anything is written, and the write is a single
    transaction: it all happens or none of it does.
    """
    data = _parse_export(Path(path))
    db.init_db()
    safety = None
    if _live_has_data():
        try:
            safety = create_backup("before-import")
        except BackupError as error:
            raise BackupError(f"Import cancelled: the safety copy of your current data "
                              f"couldn't be made. {error}") from error

    added = {"tasks": 0, "subtasks": 0, "sessions": 0, "presets": 0}
    skipped = 0
    try:
        with db.connect() as conn:
            id_map: dict[int, int] = {}
            for row in data["tasks"]:
                key = (row.get("title", ""), row.get("category") or "", row.get("due_date") or "",
                       row.get("created_at") or "")
                existing = conn.execute(
                    "SELECT id FROM tasks WHERE title=? AND IFNULL(category,'')=? AND IFNULL(due_date,'')=? "
                    "AND IFNULL(created_at,'')=?", key).fetchone()
                if existing:
                    id_map[row["id"]] = existing[0]
                    skipped += 1
                    continue
                cursor = conn.execute(
                    "INSERT INTO tasks (title, category, priority, due_date, completed, pomodoros, "
                    "created_at, completed_at, notes, recurrence) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (row["title"], row.get("category") or "Personal", row.get("priority") or "Medium",
                     row.get("due_date") or "", row.get("completed", 0), row.get("pomodoros", 0),
                     row.get("created_at"), row.get("completed_at"), row.get("notes") or "",
                     row.get("recurrence") or ""))
                id_map[row["id"]] = cursor.lastrowid
                added["tasks"] += 1
            for row in data["subtasks"]:
                new_task = id_map.get(row["task_id"])
                if new_task is None:
                    skipped += 1
                    continue
                if conn.execute("SELECT 1 FROM subtasks WHERE task_id=? AND title=?",
                                (new_task, row["title"])).fetchone():
                    skipped += 1
                    continue
                conn.execute("INSERT INTO subtasks (task_id, title, done, position) VALUES (?,?,?,?)",
                             (new_task, row["title"], row.get("done", 0), row.get("position", 0)))
                added["subtasks"] += 1
            for row in data["sessions"]:
                stamp = row["completed_at"].replace("T", " ")
                if len(stamp) == 16:
                    stamp += ":00"
                kind = row.get("session_type") or "Work"
                if conn.execute("SELECT 1 FROM sessions WHERE completed_at=? AND minutes=? "
                                "AND IFNULL(session_type,'Work')=?", (stamp, row["minutes"], kind)).fetchone():
                    skipped += 1
                    continue
                conn.execute("INSERT INTO sessions (completed_at, minutes, session_type, task_id) VALUES (?,?,?,?)",
                             (stamp, row["minutes"], kind, id_map.get(row.get("task_id"))))
                added["sessions"] += 1
            from services.preset_service import BUILTIN
            reserved = {p.name.lower() for p in BUILTIN}
            for row in data["presets"]:
                name = row["name"].strip()
                if not name or name.lower() in reserved or conn.execute(
                        "SELECT 1 FROM presets WHERE name=?", (name,)).fetchone():
                    skipped += 1
                    continue
                conn.execute("INSERT INTO presets (name, work_minutes, short_break, long_break, long_break_every) "
                             "VALUES (?,?,?,?,?)", (name, row["work_minutes"], row["short_break"],
                                                    row["long_break"], row["long_break_every"]))
                added["presets"] += 1
    except sqlite3.Error as error:
        where = f" A safety copy is at {safety}." if safety else ""
        raise BackupError(f"The import failed and nothing was changed ({error}).{where}") from error
    return ImportResult(added["tasks"], added["subtasks"], added["sessions"], added["presets"], skipped, safety)
