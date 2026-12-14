"""Aggregations behind the dashboard and statistics pages.

Everything here is computed from the sessions and tasks actually stored in
the database.  Functions return ``None`` / empty results rather than guessing
when there isn't enough data, and take an optional ``today`` so they can be
tested with a fixed date.
"""
from __future__ import annotations

from datetime import date, timedelta

from services import db
from services.settings_service import get_settings

_WORK = "session_type='Work'"
# "Most productive hour/day" is only reported once there is enough history for
# it to mean something, so a single late-night session can't headline it.
MIN_SESSIONS_FOR_PATTERNS = 8
MIN_DAYS_FOR_PATTERNS = 3


def week_start(day: date) -> date:
    """The Monday of *day*'s week."""
    return day - timedelta(days=day.weekday())


def period_totals(first: date, last: date) -> dict:
    """Focus minutes, sessions and finished tasks between two dates (inclusive)."""
    a, b = first.isoformat(), last.isoformat()
    with db.connect() as conn:
        sessions, minutes = conn.execute(
            f"SELECT COUNT(*), IFNULL(SUM(minutes),0) FROM sessions WHERE {_WORK} "
            "AND substr(completed_at,1,10) BETWEEN ? AND ?", (a, b)).fetchone()
        tasks = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE completed=1 AND substr(IFNULL(completed_at,''),1,10) BETWEEN ? AND ?",
            (a, b)).fetchone()[0]
    return {"minutes": minutes, "sessions": sessions, "tasks": tasks}


def compare_periods(days: int = 7, today: date | None = None) -> dict:
    """The last *days* days against the *days* before them."""
    today = today or date.today()
    current = period_totals(today - timedelta(days=days - 1), today)
    previous = period_totals(today - timedelta(days=2 * days - 1), today - timedelta(days=days))
    change = None
    if previous["minutes"]:
        change = round((current["minutes"] - previous["minutes"]) / previous["minutes"] * 100)
    return {"days": days, "current": current, "previous": previous, "minutes_change_pct": change}


def focus_by_category(since: str | None = None) -> list[tuple[str, int]]:
    """Focus minutes per task category; sessions without a task are "No task"."""
    where = f"WHERE s.{_WORK}" + (" AND substr(s.completed_at,1,10)>=?" if since else "")
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT IFNULL(NULLIF(t.category,''), CASE WHEN s.task_id IS NULL THEN 'No task' ELSE 'Other' END),
                       SUM(s.minutes)
                FROM sessions s LEFT JOIN tasks t ON t.id = s.task_id
                {where} GROUP BY 1 HAVING SUM(s.minutes) > 0 ORDER BY 2 DESC""",
            (since,) if since else ()).fetchall()
    return [(name, minutes) for name, minutes in rows]


def weekly_trend(weeks: int = 8, today: date | None = None) -> list[dict]:
    """Per calendar week (Monday start), oldest first, ending with this week."""
    today = today or date.today()
    this_week = week_start(today)
    out = []
    for back in range(weeks - 1, -1, -1):
        start = this_week - timedelta(weeks=back)
        totals = period_totals(start, start + timedelta(days=6))
        out.append({"week_start": start.isoformat(), **totals})
    return out


def _work_sessions_count() -> tuple[int, int]:
    with db.connect() as conn:
        return conn.execute(
            f"SELECT COUNT(*), COUNT(DISTINCT substr(completed_at,1,10)) FROM sessions WHERE {_WORK}").fetchone()


def hour_profile() -> dict:
    """Focus minutes by hour of day.  ``best_hour`` is ``None`` until the data is sufficient."""
    count, days = _work_sessions_count()
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT CAST(substr(completed_at,12,2) AS INTEGER), SUM(minutes) FROM sessions
                WHERE {_WORK} AND length(completed_at) >= 13 GROUP BY 1""").fetchall()
    by_hour = [0] * 24
    for hour, minutes in rows:
        if hour is not None and 0 <= hour < 24:
            by_hour[hour] = minutes or 0
    reliable = count >= MIN_SESSIONS_FOR_PATTERNS and days >= MIN_DAYS_FOR_PATTERNS
    best = max(range(24), key=lambda h: by_hour[h]) if reliable and any(by_hour) else None
    return {"by_hour": by_hour, "best_hour": best, "sessions": count, "days": days, "reliable": reliable}


def weekday_profile() -> dict:
    """Focus minutes by weekday (Monday = 0).  ``best_day`` is ``None`` until there is enough data."""
    count, days = _work_sessions_count()
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT CAST(strftime('%w', completed_at) AS INTEGER), SUM(minutes) FROM sessions
                WHERE {_WORK} AND completed_at IS NOT NULL GROUP BY 1""").fetchall()
    by_day = [0] * 7                                   # Monday first
    for sunday_first, minutes in rows:
        if sunday_first is not None:
            by_day[(sunday_first - 1) % 7] = minutes or 0
    reliable = count >= MIN_SESSIONS_FOR_PATTERNS and days >= MIN_DAYS_FOR_PATTERNS
    best = max(range(7), key=lambda d: by_day[d]) if reliable and any(by_day) else None
    return {"by_day": by_day, "best_day": best, "sessions": count, "days": days, "reliable": reliable}


def goal_progress(today: date | None = None) -> dict:
    """Daily and weekly goal progress, in focus sessions."""
    today = today or date.today()
    settings = get_settings()
    monday = week_start(today)
    with db.connect() as conn:
        day_done = conn.execute(
            f"SELECT COUNT(*) FROM sessions WHERE {_WORK} AND substr(completed_at,1,10)=?",
            (today.isoformat(),)).fetchone()[0]
        week_done = conn.execute(
            f"SELECT COUNT(*) FROM sessions WHERE {_WORK} AND substr(completed_at,1,10) BETWEEN ? AND ?",
            (monday.isoformat(), today.isoformat())).fetchone()[0]
    return {"daily": (day_done, settings["daily_goal"]),
            "weekly": (week_done, settings["weekly_goal"]),
            "week_start": monday.isoformat()}


def recent_activity(limit: int = 8) -> list[dict]:
    """Latest finished sessions and completed tasks, newest first."""
    with db.connect() as conn:
        sessions = conn.execute(
            """SELECT s.completed_at, s.minutes, s.session_type, t.title FROM sessions s
               LEFT JOIN tasks t ON t.id = s.task_id
               WHERE s.completed_at IS NOT NULL ORDER BY s.completed_at DESC, s.id DESC LIMIT ?""",
            (limit,)).fetchall()
        tasks = conn.execute(
            "SELECT completed_at, title FROM tasks WHERE completed=1 AND completed_at IS NOT NULL "
            "ORDER BY completed_at DESC LIMIT ?", (limit,)).fetchall()
    events = []
    for when, minutes, kind, title in sessions:
        text = f"{minutes} min focus" if kind == "Work" else f"{minutes} min {kind.lower()}"
        if kind == "Work" and title:
            text += f" on “{title}”"
        events.append({"when": when, "kind": "session" if kind == "Work" else "break", "text": text})
    for when, title in tasks:
        events.append({"when": when, "kind": "task", "text": f"Completed “{title}”"})
    events.sort(key=lambda e: e["when"], reverse=True)
    return events[:limit]
