"""Create, read, update and delete tasks."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

import config
from services import db

MAX_TITLE_LENGTH = 120
MAX_NOTES_LENGTH = 2000
MAX_SUBTASK_LENGTH = 120

# Recurrence rules as stored in the database ('' = does not repeat).
RECURRENCE_RULES = ("", "daily", "weekdays", "weekly", "monthly")
SORT_OPTIONS = ("Priority", "Due date", "Newest", "Title", "Most sessions")

# Sorting urgent work first.  Done in SQL so the UI never has to re-sort.
_PRIORITY_RANK = """CASE priority
    WHEN 'Urgent' THEN 4 WHEN 'High' THEN 3 WHEN 'Medium' THEN 2 WHEN 'Low' THEN 1 ELSE 0 END"""

_COLUMNS = "id, title, category, priority, due_date, completed, pomodoros"


def initialize_tasks() -> None:
    """Kept for backwards compatibility – the schema is created in db.init_db()."""
    db.init_db()


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def parse_due_date(text: str | None, today: date | None = None) -> str:
    """Turn user input into ``YYYY-MM-DD`` (or ``''`` for "no due date").

    Accepts ISO dates (``2026-07-31``, ``2026/07/31``) and the words
    ``today`` / ``tomorrow``.  Raises ``ValueError`` for anything else, so the
    UI can show a useful message instead of silently saving garbage (which
    used to crash the calendar page later on).
    """
    value = (text or "").strip().lower()
    if not value:
        return ""
    today = today or date.today()
    if value == "today":
        return today.isoformat()
    if value == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    try:
        return datetime.strptime(value.replace("/", "-"), "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ValueError("Use the format YYYY-MM-DD, or type 'today' or 'tomorrow'.") from None


def _validate(title: str, category: str, priority: str, due_date: str | None) -> tuple[str, str, str, str]:
    title = (title or "").strip()
    if not title:
        raise ValueError("Give the task a title.")
    if len(title) > MAX_TITLE_LENGTH:
        raise ValueError(f"Keep the title under {MAX_TITLE_LENGTH} characters.")
    if category not in config.CATEGORIES:
        raise ValueError("Pick one of the available categories.")
    if priority not in config.PRIORITIES:
        raise ValueError("Pick one of the available priorities.")
    return title, category, priority, parse_due_date(due_date)


def normalize_recurrence(value: str | None) -> str:
    """``"Weekly"`` / ``"weekly"`` -> ``"weekly"``; ``"None"``, ``""`` -> ``""``."""
    text = (value or "").strip().lower()
    if text in ("", "none", "no", "never", "does not repeat"):
        return ""
    if text not in RECURRENCE_RULES:
        raise ValueError("Pick one of the available repeat options.")
    return text


def _clean_notes(notes: str | None) -> str:
    notes = (notes or "").strip()
    if len(notes) > MAX_NOTES_LENGTH:
        raise ValueError(f"Keep notes under {MAX_NOTES_LENGTH} characters.")
    return notes


def next_occurrence(due: date, rule: str, today: date | None = None) -> date:
    """The next due date for a repeating task that was just completed.

    It is always later than *due*, and never in the past: a daily task that is
    three days late comes back *today*, not three times in a row.
    Monthly tasks keep their day of the month, clamped to short months.
    """
    today = today or date.today()

    def step(day: date) -> date:
        if rule == "daily":
            return day + timedelta(days=1)
        if rule == "weekdays":
            day += timedelta(days=1)
            while day.weekday() >= 5:
                day += timedelta(days=1)
            return day
        if rule == "weekly":
            return day + timedelta(days=7)
        if rule == "monthly":
            year, month0 = divmod(day.year * 12 + (day.month - 1) + 1, 12)
            month = month0 + 1
            return date(year, month, min(due.day, calendar.monthrange(year, month)[1]))
        raise ValueError(f"Unknown recurrence rule: {rule}")

    nxt = step(due)
    while nxt < today:
        nxt = step(nxt)
    return nxt


# --------------------------------------------------------------------------
# CRUD
# --------------------------------------------------------------------------

def add_task(title, category, priority, due_date="", notes="", recurrence="") -> int:
    title, category, priority, due = _validate(title, category, priority, due_date)
    notes, rule = _clean_notes(notes), normalize_recurrence(recurrence)
    if rule and not due:
        raise ValueError("Repeating tasks need a due date to repeat from.")
    with db.connect() as conn:
        cursor = conn.execute(
            "INSERT INTO tasks (title, category, priority, due_date, created_at, notes, recurrence) "
            "VALUES (?,?,?,?,?,?,?)",
            (title, category, priority, due, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), notes, rule),
        )
        return cursor.lastrowid


_ORDER = {
    "Priority": f"""completed ASC, {_PRIORITY_RANK} DESC,
                 CASE WHEN due_date IS NULL OR due_date='' THEN 1 ELSE 0 END, due_date ASC, id DESC""",
    "Due date": """completed ASC,
                 CASE WHEN due_date IS NULL OR due_date='' THEN 1 ELSE 0 END, due_date ASC,
                 """ + _PRIORITY_RANK + """ DESC, id DESC""",
    "Newest": "completed ASC, id DESC",
    "Title": "completed ASC, title COLLATE NOCASE ASC, id DESC",
    "Most sessions": "completed ASC, IFNULL(pomodoros,0) DESC, id DESC",
}


def get_tasks(search: str = "", category: str = "All", priority: str = "All",
              status: str = "All", sort: str = "Priority", today: date | None = None) -> list[tuple]:
    """Return ``(id, title, category, priority, due_date, completed, pomodoros)`` rows.

    ``status`` is ``All`` / ``Active`` / ``Done`` / ``Overdue``.  ``search``
    looks at the title, the notes and the checklist items.  ``sort`` is one
    of :data:`SORT_OPTIONS`; open tasks always come before finished ones.
    """
    clauses, params = [], []
    if search.strip():
        escaped = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        clauses.append(
            "(title LIKE ? ESCAPE '\\' OR IFNULL(notes,'') LIKE ? ESCAPE '\\' OR EXISTS "
            "(SELECT 1 FROM subtasks st WHERE st.task_id=tasks.id AND st.title LIKE ? ESCAPE '\\'))")
        params += [like, like, like]
    if category not in ("", "All"):
        clauses.append("category=?")
        params.append(category)
    if priority not in ("", "All"):
        clauses.append("priority=?")
        params.append(priority)
    if status == "Active":
        clauses.append("completed=0")
    elif status == "Done":
        clauses.append("completed=1")
    elif status == "Overdue":
        clauses.append("completed=0 AND due_date IS NOT NULL AND due_date!='' AND due_date<?")
        params.append((today or date.today()).isoformat())

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order = _ORDER.get(sort, _ORDER["Priority"])
    query = f"SELECT {_COLUMNS} FROM tasks {where} ORDER BY {order}"
    with db.connect() as conn:
        return conn.execute(query, params).fetchall()


def get_task(task_id: int):
    with db.connect() as conn:
        return conn.execute(f"SELECT {_COLUMNS} FROM tasks WHERE id=?", (task_id,)).fetchone()


def update_task(task_id, title, category, priority, due_date="", notes=None, recurrence=None) -> None:
    """Edit a task.  ``notes`` / ``recurrence`` left as ``None`` are not touched."""
    title, category, priority, due = _validate(title, category, priority, due_date)
    with db.connect() as conn:
        row = conn.execute("SELECT recurrence FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("That task no longer exists.")
        rule = row[0] or "" if recurrence is None else normalize_recurrence(recurrence)
        if rule and not due:
            raise ValueError("Repeating tasks need a due date to repeat from.")
        fields = ["title=?", "category=?", "priority=?", "due_date=?", "recurrence=?"]
        values = [title, category, priority, due, rule]
        if notes is not None:
            fields.append("notes=?")
            values.append(_clean_notes(notes))
        conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id=?", (*values, task_id))


def complete_task(task_id: int, today: date | None = None) -> int | None:
    """Mark a task done.  Returns the id of the next occurrence for repeating
    tasks (created exactly once, only when the task was actually open)."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db.connect() as conn:
        row = conn.execute(
            "SELECT completed, title, category, priority, due_date, notes, recurrence FROM tasks WHERE id=?",
            (task_id,)).fetchone()
        if row is None or row[0]:
            return None
        conn.execute("UPDATE tasks SET completed=1, completed_at=? WHERE id=?", (now, task_id))
        _, title, category, priority, due, notes, rule = row
        if not rule or not due:
            return None
        try:
            next_due = next_occurrence(date.fromisoformat(due), rule, today).isoformat()
        except ValueError:
            return None                      # damaged due date or rule: finish the task, don't repeat it
        cursor = conn.execute(
            "INSERT INTO tasks (title, category, priority, due_date, created_at, notes, recurrence) "
            "VALUES (?,?,?,?,?,?,?)", (title, category, priority, next_due, now, notes or "", rule))
        new_id = cursor.lastrowid
        conn.execute(
            "INSERT INTO subtasks (task_id, title, done, position) "
            "SELECT ?, title, 0, position FROM subtasks WHERE task_id=? ORDER BY position, id",
            (new_id, task_id))
        return new_id


def reopen_task(task_id: int) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE tasks SET completed=0, completed_at=NULL WHERE id=?", (task_id,))


def delete_task(task_id: int) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM subtasks WHERE task_id=?", (task_id,))
        conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        conn.execute("UPDATE sessions SET task_id=NULL WHERE task_id=?", (task_id,))


def add_pomodoro(task_id: int) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE tasks SET pomodoros = IFNULL(pomodoros,0) + 1 WHERE id=?", (task_id,))


def count_pending() -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM tasks WHERE completed=0").fetchone()[0]


# --------------------------------------------------------------------------
# Details, checklist items and session history
# --------------------------------------------------------------------------

def get_task_details(task_id: int) -> dict | None:
    """Everything about one task, including checklist items and focus totals."""
    with db.connect() as conn:
        row = conn.execute(
            f"SELECT {_COLUMNS}, IFNULL(notes,''), IFNULL(recurrence,''), created_at, completed_at "
            "FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            return None
        count, minutes = conn.execute(
            "SELECT COUNT(*), IFNULL(SUM(minutes),0) FROM sessions WHERE task_id=? AND session_type='Work'",
            (task_id,)).fetchone()
    keys = ("id", "title", "category", "priority", "due_date", "completed", "pomodoros",
            "notes", "recurrence", "created_at", "completed_at")
    details = dict(zip(keys, row))
    details.update(subtasks=get_subtasks(task_id), sessions=count, focus_minutes=minutes)
    return details


def task_extras() -> dict[int, tuple[str, bool]]:
    """``{task_id: (recurrence, has_notes)}`` so the list can show small indicators."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, IFNULL(recurrence,''), TRIM(IFNULL(notes,''))!='' FROM tasks").fetchall()
    return {task_id: (rule, bool(notes)) for task_id, rule, notes in rows}


def get_subtasks(task_id: int) -> list[tuple]:
    """``(id, title, done)`` checklist rows in the order they were arranged."""
    with db.connect() as conn:
        return conn.execute(
            "SELECT id, title, done FROM subtasks WHERE task_id=? ORDER BY position, id", (task_id,)).fetchall()


def subtask_counts() -> dict[int, tuple[int, int]]:
    """``{task_id: (done, total)}`` for every task that has a checklist."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT task_id, IFNULL(SUM(done),0), COUNT(*) FROM subtasks GROUP BY task_id").fetchall()
    return {task_id: (done, total) for task_id, done, total in rows}


def add_subtask(task_id: int, title: str) -> int:
    title = (title or "").strip()
    if not title:
        raise ValueError("Give the checklist item a title.")
    if len(title) > MAX_SUBTASK_LENGTH:
        raise ValueError(f"Keep checklist items under {MAX_SUBTASK_LENGTH} characters.")
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
            raise ValueError("That task no longer exists.")
        position = conn.execute(
            "SELECT IFNULL(MAX(position),0)+1 FROM subtasks WHERE task_id=?", (task_id,)).fetchone()[0]
        return conn.execute(
            "INSERT INTO subtasks (task_id, title, done, position) VALUES (?,?,0,?)",
            (task_id, title, position)).lastrowid


def set_subtask_done(subtask_id: int, done: bool) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE subtasks SET done=? WHERE id=?", (1 if done else 0, subtask_id))


def delete_subtask(subtask_id: int) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM subtasks WHERE id=?", (subtask_id,))


def get_task_sessions(task_id: int, limit: int = 20) -> list[tuple]:
    """Recent focus sessions logged against a task: ``(completed_at, minutes)``."""
    with db.connect() as conn:
        return conn.execute(
            "SELECT completed_at, minutes FROM sessions WHERE task_id=? AND session_type='Work' "
            "ORDER BY id DESC LIMIT ?", (task_id, limit)).fetchall()


# --------------------------------------------------------------------------
# What to do next
# --------------------------------------------------------------------------

_RANK = {"Urgent": 4, "High": 3, "Medium": 2, "Low": 1}


def recommend_next(today: date | None = None) -> dict | None:
    """Pick the open task to work on next, and say *why*.

    The rule is deliberately simple and visible:

    1. overdue tasks (the longer overdue and the higher the priority, the earlier),
    2. tasks due today, 3. tasks due within three days,
    4. everything else by priority (dated tasks before undated ones).
    """
    today = today or date.today()
    best, best_score = None, None
    for task_id, title, category, priority, due, _completed, _pom in get_tasks(status="Active"):
        rank = _RANK.get(priority, 0)
        if due:
            try:
                days = (date.fromisoformat(due) - today).days
            except ValueError:
                days = None
        else:
            days = None
        if days is not None and days < 0:
            score, reason = 3000 + min(-days, 60) * 10 + rank * 5, f"Overdue by {-days} day{'s' if days != -1 else ''}"
        elif days == 0:
            score, reason = 2000 + rank * 5, "Due today"
        elif days is not None and days <= 3:
            score, reason = 1000 + rank * 5 - days, f"Due in {days} day{'s' if days != 1 else ''}"
        elif days is not None:
            score, reason = rank * 50 + 10 - min(days, 10), f"Due {due}"
        else:
            score, reason = rank * 50, "No due date"
        reason += f" · {priority} priority"
        if best_score is None or score > best_score:
            best_score, best = score, {"id": task_id, "title": title, "category": category,
                                       "priority": priority, "due_date": due or "", "reason": reason}
    return best
