"""Plain-language observations about the user's focus habits.

These are simple, transparent rules over the user's own history.  Nothing is
sent anywhere and no AI service is involved.  Every tip comes with the
numbers it was based on (``details``), so the reasoning can always be checked.
"""
from __future__ import annotations

from datetime import date

from services import analytics_service, db

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

METHOD = ("Insights are fixed rules applied to your own sessions and tasks on this computer. "
          "Patterns such as your best hour or weekday only appear after "
          f"{analytics_service.MIN_SESSIONS_FOR_PATTERNS} focus sessions on at least "
          f"{analytics_service.MIN_DAYS_FOR_PATTERNS} different days.")


def _hour_label(hour: int) -> str:
    return f"{hour:02d}:00\u2013{(hour + 1) % 24:02d}:00"


def get_insights(today: date | None = None) -> dict:
    """Return ``{"metrics": [(icon, label, value)], "tips": [str], "details": [{"tip", "why"}], "method": str}``."""
    today = today or date.today()
    with db.connect() as conn:
        total_tasks = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        done_tasks = conn.execute("SELECT COUNT(*) FROM tasks WHERE completed=1").fetchone()[0]
        sessions, minutes, active_days = conn.execute(
            "SELECT COUNT(*), IFNULL(SUM(minutes),0), COUNT(DISTINCT substr(completed_at,1,10)) "
            "FROM sessions WHERE session_type='Work'").fetchone()
        category = conn.execute(
            """SELECT IFNULL(NULLIF(category,''),'Other'), COUNT(*) FROM tasks
               GROUP BY 1 ORDER BY 2 DESC LIMIT 1""").fetchone()
        overdue = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE completed=0 AND due_date!='' AND due_date<?",
            (today.isoformat(),)).fetchone()[0]

    completion = round(done_tasks / total_tasks * 100) if total_tasks else 0
    average = round(minutes / active_days) if active_days else 0
    hours, weekdays = analytics_service.hour_profile(), analytics_service.weekday_profile()
    week = analytics_service.compare_periods(7, today)
    goals = analytics_service.goal_progress(today)

    metrics = [
        ("check", "Task completion", f"{completion}%"),
        ("timer", "Focus sessions", str(sessions)),
        ("clock", "Total focus time", _format_minutes(minutes)),
        ("target", "Average per active day", f"{average} min"),
    ]
    if category:
        metrics.append(("layers", "Most used category", category[0]))
    if weekdays["best_day"] is not None:
        metrics.append(("flame", "Most productive day", _WEEKDAYS[weekdays["best_day"]]))
    if hours["best_hour"] is not None:
        metrics.append(("sun", "Most productive hour", _hour_label(hours["best_hour"])))

    details: list[dict] = []

    def tip(text: str, why: str) -> None:
        details.append({"tip": text, "why": why})

    if sessions == 0:
        tip("Start your first Pomodoro on the timer page. Insights appear after a few sessions.",
            "No focus sessions are stored yet.")
    else:
        if overdue:
            tip(f"{overdue} task{'s are' if overdue != 1 else ' is'} overdue. Pick the oldest one for your next session.",
                f"{overdue} open task(s) have a due date before today.")
        if total_tasks and completion < 50:
            tip("Finish a couple of small tasks first to build momentum.",
                f"{done_tasks} of {total_tasks} tasks are done ({completion}%, rule: under 50%).")
        elif total_tasks and completion < 80:
            tip("You are close to consistent: aim for an 80% completion rate.",
                f"{done_tasks} of {total_tasks} tasks are done ({completion}%, rule: 50\u201379%).")
        elif total_tasks:
            tip("Excellent task completion. Keep your current routine.",
                f"{done_tasks} of {total_tasks} tasks are done ({completion}%, rule: 80% or more).")
        if week["previous"]["minutes"] and week["minutes_change_pct"] is not None:
            change = week["minutes_change_pct"]
            if change <= -25:
                tip(f"Focus time is down {abs(change)}% on the week before. Try one short session to restart the habit.",
                    f"Last 7 days: {week['current']['minutes']} min; the 7 days before: {week['previous']['minutes']} min.")
            elif change >= 25:
                tip(f"Focus time is up {change}% on the week before. Nice momentum.",
                    f"Last 7 days: {week['current']['minutes']} min; the 7 days before: {week['previous']['minutes']} min.")
        done_week, goal_week = goals["weekly"]
        if goal_week and done_week >= goal_week:
            tip("You've reached this week's session goal.", f"{done_week} sessions since Monday; goal is {goal_week}.")
        if hours["best_hour"] is not None:
            tip(f"Your most focused hour is {_hour_label(hours['best_hour'])}. Protect it for hard tasks.",
                f"Most focus minutes fall in that hour across {hours['sessions']} sessions on {hours['days']} days.")
        if average < 60:
            tip("Try for 60 focused minutes on each active day.",
                f"You average {average} min on the {active_days} day(s) you focused (rule: under 60).")
        elif average < 120:
            tip("Stretch to 120 focused minutes a day for a deeper habit.",
                f"You average {average} min on the {active_days} day(s) you focused (rule: 60\u2013119).")
        else:
            tip("Strong focus habit. Keep taking your breaks so it stays sustainable.",
                f"You average {average} min on the {active_days} day(s) you focused (rule: 120 or more).")
        if sessions < 20:
            tip("A few more sessions will make these insights more reliable.",
                f"Only {sessions} focus session(s) are stored (rule: fewer than 20).")
        elif sessions > 100:
            tip("With 100+ sessions logged, consider raising your daily goal.",
                f"{sessions} focus sessions are stored (rule: more than 100).")

    return {"metrics": metrics, "tips": [d["tip"] for d in details], "details": details, "method": METHOD}


def _format_minutes(total: int) -> str:
    hours, minutes = divmod(int(total), 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes} min"
