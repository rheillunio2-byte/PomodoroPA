"""CSV and summary export.  (The file dialog lives in the UI layer, not here.)"""
from __future__ import annotations

import csv
import os
from datetime import date, datetime, timedelta

import config
from services import analytics_service, db
from services._ranges import start_date
from services.statistics_service import get_statistics

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _safe(value):
    """Stop spreadsheets treating text as a formula (CSV injection).

    A task called ``=HYPERLINK(...)`` would otherwise run when the file is
    opened in Excel.  Numbers pass through untouched; text starting with a
    formula character gets a leading apostrophe.
    """
    if isinstance(value, str) and value.startswith(_FORMULA_STARTS):
        return "'" + value
    return value


def _write_csv(path: str, header: list[str], rows) -> int:
    count = 0
    temp = f"{path}.tmp"
    try:
        with open(temp, "w", newline="", encoding="utf-8-sig") as handle:     # BOM: Excel reads UTF-8 correctly
            writer = csv.writer(handle)
            writer.writerow(header)
            for row in rows:
                writer.writerow([_safe(cell) for cell in row])
                count += 1
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            try:
                os.remove(temp)
            except OSError:
                pass
    return count


def export_sessions_csv(path: str, filter_type: str = "All Time", date_from=None, date_to=None) -> int:
    """Write sessions to *path*; returns the number of rows exported.

    Columns: date, time, minutes, type, task and its category.  The optional
    filters are the same ones the History page offers.
    """
    from services.history_service import _parse_day
    clauses, params = [], []
    since = start_date(filter_type)
    first, last = _parse_day(date_from, "The start date"), _parse_day(date_to, "The end date")
    for bound, op in ((since, ">="), (first, ">="), (last, "<=")):
        if bound:
            clauses.append(f"substr(s.completed_at,1,10){op}?")
            params.append(bound)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT s.completed_at, s.minutes, s.session_type, IFNULL(t.title,''), IFNULL(t.category,'')
                FROM sessions s LEFT JOIN tasks t ON t.id = s.task_id
                {where} ORDER BY s.completed_at, s.id""", params).fetchall()

    def shaped():
        for when, minutes, kind, title, category in rows:
            day, _, clock = (when or "").partition(" ")
            yield day, clock, minutes, kind, title, category

    return _write_csv(path, ["Date", "Time", "Minutes", "Type", "Task", "Category"], shaped())


def export_tasks_csv(path: str) -> int:
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT t.title, t.category, t.priority, t.due_date, t.completed, t.pomodoros,
                      IFNULL(t.recurrence,''), IFNULL(t.notes,''),
                      (SELECT COUNT(*) FROM subtasks st WHERE st.task_id=t.id AND st.done=1),
                      (SELECT COUNT(*) FROM subtasks st WHERE st.task_id=t.id),
                      IFNULL(t.created_at,''), IFNULL(t.completed_at,'')
               FROM tasks t ORDER BY t.id""").fetchall()

    def shaped():
        for (title, category, priority, due, done, pomodoros, rule, notes,
             checks_done, checks_total, created, completed) in rows:
            yield (title, category, priority, due or "", "Yes" if done else "No", pomodoros or 0,
                   rule or "none", f"{checks_done}/{checks_total}" if checks_total else "",
                   notes, created, completed)

    return _write_csv(path, ["Title", "Category", "Priority", "Due date", "Completed", "Pomodoros",
                             "Repeats", "Checklist", "Notes", "Created", "Completed at"], shaped())


def build_summary(range_name: str = "Week", today: date | None = None) -> str:
    """A Markdown productivity summary.  Every figure is read from the database."""
    today = today or date.today()
    stats = get_statistics(range_name)
    since = start_date(range_name, today)
    first = date.fromisoformat(since) if since else None
    compare = analytics_service.compare_periods({"Today": 1, "Week": 7, "Month": 30}.get(range_name, 7), today)
    goals = analytics_service.goal_progress(today)
    categories = analytics_service.focus_by_category(since)
    lines = [
        f"# FocusFlow summary — {range_name}",
        "",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} from the local FocusFlow database.",
        f"Range: {first.isoformat() if first else 'all recorded history'} to {today.isoformat()}.",
        "",
        "## Totals",
        f"- Focus sessions: {stats['sessions']}",
        f"- Focus time: {stats['focus']} min",
        f"- Average session: {stats['avg_session']} min",
        f"- Tasks completed in range: {stats['completed']}",
        f"- Tasks pending now: {stats['pending']}",
        f"- Overall task completion: {stats['completion']}%",
        "",
        "## Goals",
        f"- Today: {goals['daily'][0]} of {goals['daily'][1]} sessions",
        f"- This week (since {goals['week_start']}): {goals['weekly'][0]} of {goals['weekly'][1]} sessions",
        "",
        f"## Compared with the previous {compare['days']} day(s)",
        f"- Focus time: {compare['current']['minutes']} min vs {compare['previous']['minutes']} min"
        + (f" ({compare['minutes_change_pct']:+d}%)" if compare["minutes_change_pct"] is not None else
           " (no earlier data to compare with)"),
        f"- Sessions: {compare['current']['sessions']} vs {compare['previous']['sessions']}",
        f"- Tasks completed: {compare['current']['tasks']} vs {compare['previous']['tasks']}",
        "",
        "## Focus time by category",
    ]
    lines += [f"- {name}: {minutes} min" for name, minutes in categories] or ["- No focus time recorded in this range."]
    lines += ["", "---",
              "Figures are counted directly from your sessions and tasks; nothing is estimated."]
    return "\n".join(lines) + "\n"


def export_summary(path: str, range_name: str = "Week") -> int:
    """Write :func:`build_summary` to *path*; returns the number of lines."""
    text = build_summary(range_name)
    temp = f"{path}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            try:
                os.remove(temp)
            except OSError:
                pass
    return text.count("\n")
