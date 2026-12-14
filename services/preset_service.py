"""Pomodoro presets: a few built-in rhythms plus the user's own.

A preset is just four numbers (focus, short break, long break, sessions per
cycle).  Applying one copies those numbers into the normal settings, so the
timer needs no special support for presets.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from services import db
from services.settings_service import get_settings, update_settings

MAX_NAME = 30


@dataclass(frozen=True)
class Preset:
    name: str
    work: int
    short: int
    long: int
    every: int
    builtin: bool = False

    @property
    def summary(self) -> str:
        return f"{self.work}/{self.short}/{self.long} · every {self.every}"


BUILTIN = (
    Preset("Classic", 25, 5, 15, 4, True),
    Preset("Short sprints", 15, 3, 10, 4, True),
    Preset("Deep work", 50, 10, 30, 3, True),
    Preset("Ultradian", 90, 20, 30, 2, True),
)


def _validated(name: str, work, short, long, every) -> Preset:
    name = (name or "").strip()
    if not name:
        raise ValueError("Give the preset a name.")
    if len(name) > MAX_NAME:
        raise ValueError(f"Keep the preset name under {MAX_NAME} characters.")
    if name.lower() in {p.name.lower() for p in BUILTIN}:
        raise ValueError("That name is used by a built-in preset.")
    # Reuse the settings validation so presets obey exactly the same limits.
    from services.settings_service import _clean
    return Preset(name, _clean("work_minutes", work), _clean("short_break", short),
                  _clean("long_break", long), _clean("long_break_every", every))


def list_presets() -> list[Preset]:
    """Built-in presets first, then the user's, alphabetically."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT name, work_minutes, short_break, long_break, long_break_every "
            "FROM presets ORDER BY name COLLATE NOCASE").fetchall()
    return list(BUILTIN) + [Preset(*row) for row in rows]


def find_preset(name: str) -> Preset | None:
    return next((p for p in list_presets() if p.name == name), None)


def save_preset(name: str, work, short, long, every) -> Preset:
    """Create a preset, or update the user's own preset with the same name."""
    preset = _validated(name, work, short, long, every)
    with db.connect() as conn:
        try:
            conn.execute(
                """INSERT INTO presets (name, work_minutes, short_break, long_break, long_break_every)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(name) DO UPDATE SET work_minutes=excluded.work_minutes,
                       short_break=excluded.short_break, long_break=excluded.long_break,
                       long_break_every=excluded.long_break_every""",
                (preset.name, preset.work, preset.short, preset.long, preset.every))
        except sqlite3.IntegrityError as error:       # pragma: no cover - defensive
            raise ValueError("Couldn't save that preset.") from error
    return preset


def delete_preset(name: str) -> bool:
    """Delete one of the user's presets.  Built-ins can't be deleted."""
    if any(p.name == name for p in BUILTIN):
        raise ValueError("Built-in presets can't be deleted.")
    with db.connect() as conn:
        deleted = conn.execute("DELETE FROM presets WHERE name=?", (name,)).rowcount
    if deleted and get_settings()["active_preset"] == name:
        update_settings(active_preset="")
    return bool(deleted)


def apply_preset(name: str) -> Preset:
    """Copy a preset's numbers into the settings and remember which one is active."""
    preset = find_preset(name)
    if preset is None:
        raise ValueError("That preset no longer exists.")
    update_settings(work_minutes=preset.work, short_break=preset.short,
                    long_break=preset.long, long_break_every=preset.every,
                    active_preset=preset.name)
    return preset


def matching_preset() -> str:
    """Name of the preset whose numbers equal the current settings ('' if none)."""
    s = get_settings()
    current = (s["work_minutes"], s["short_break"], s["long_break"], s["long_break_every"])
    for preset in list_presets():
        if (preset.work, preset.short, preset.long, preset.every) == current:
            return preset.name
    return ""
