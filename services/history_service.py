"""Finished sessions, newest first."""
from __future__ import annotations

from datetime import date

from services import db
from services._ranges import start_date


def _parse_day(value: str | date | None, label: str) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value).strip().replace("/", "-")).isoformat()
    except ValueError:
        raise ValueError(f"{label} must be a date like 2026-07-31.") from None


def get_history(filter_type: str = "All Time", search: str = "", session_type: str = "All",
                date_from: str | date | None = None, date_to: str | date | None = None,
                task_id: int | None = None, today: date | None = None) -> list[tuple]:
    """Return ``(completed_at, minutes, session_type, task_title)`` rows.

    ``filter_type``: ``All Time`` / ``Today`` / ``This Week`` / ``This Month``
    (the last 1 / 7 / 30 days).  ``date_from`` / ``date_to`` give an exact
    inclusive range and are combined with it.  ``session_type`` is
    ``All`` / ``Work`` / ``Breaks``.  Raises ``ValueError`` for a bad date or an
    inverted range so the UI can say so.
    """
    clauses, params = [], []
    since = start_date(filter_type, today)
    first, last = _parse_day(date_from, "The start date"), _parse_day(date_to, "The end date")
    if first and last and first > last:
        raise ValueError("The start date is after the end date.")
    if since:
        clauses.append("substr(s.completed_at,1,10)>=?")
        params.append(since)
    if first:
        clauses.append("substr(s.completed_at,1,10)>=?")
        params.append(first)
    if last:
        clauses.append("substr(s.completed_at,1,10)<=?")
        params.append(last)
    if session_type == "Work":
        clauses.append("s.session_type='Work'")
    elif session_type == "Breaks":
        clauses.append("s.session_type!='Work'")
    if task_id is not None:
        clauses.append("s.task_id=?")
        params.append(task_id)
    if search.strip():
        clauses.append("(s.completed_at LIKE ? OR s.session_type LIKE ? OR IFNULL(t.title,'') LIKE ? "
                       "OR IFNULL(t.category,'') LIKE ?)")
        params += [f"%{search.strip()}%"] * 4
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.connect() as conn:
        return conn.execute(
            f"""SELECT s.completed_at, s.minutes, s.session_type, t.title
                FROM sessions s LEFT JOIN tasks t ON t.id = s.task_id
                {where} ORDER BY s.completed_at DESC, s.id DESC""", params).fetchall()


def get_history_details(**filters) -> list[dict]:
    """Like :func:`get_history`, but as dicts (``completed_at``, ``minutes``, ``type``, ``task``)."""
    rows = get_history(**filters)
    return [{"completed_at": when, "minutes": minutes, "type": kind, "task": title or ""}
            for when, minutes, kind, title in rows]
