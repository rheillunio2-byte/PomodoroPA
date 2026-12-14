"""Short feedback messages shown when a phase finishes.

The factual part always comes from real numbers (sessions done today against
the daily goal).  The optional "motivation" line is a small fixed set of
encouraging sentences: it is picked deterministically from the session count,
so tests are stable, and it never states anything about the user's data.
"""
from __future__ import annotations

_ENCOURAGEMENT = (
    "Small sessions add up.",
    "Nice work. Stretch your legs.",
    "One more focused block is always possible.",
    "Consistency beats intensity.",
    "Rest is part of the work.",
)


def finished_message(finished: str, today_count: int, daily_goal: int, motivation: bool = False) -> str:
    """Message for a phase that just ended.

    *finished* is ``"Work"``, ``"Short Break"`` or ``"Long Break"``;
    *today_count* counts today's focus sessions **including** the one just done.
    """
    if finished == "Work":
        if daily_goal and today_count == daily_goal:
            text = f"Focus session complete. That's your daily goal: {today_count} of {daily_goal}!"
        elif daily_goal and today_count > daily_goal:
            text = f"Focus session complete. {today_count} today, past your goal of {daily_goal}."
        elif daily_goal:
            text = f"Focus session complete. {today_count} of {daily_goal} today. Time for a break."
        else:
            text = "Focus session complete. Time for a break."
        if motivation:
            text += " " + _ENCOURAGEMENT[today_count % len(_ENCOURAGEMENT)]
        return text
    return "Break over. Ready to focus?"
