"""Short feedback sounds, played off the UI thread.

v1 imported ``winsound`` at module level (crashing on macOS/Linux) and called
``winsound.Beep`` directly, which blocks for its full duration and froze the
window for half a second.  The sound can be chosen in Settings.
"""
from __future__ import annotations

import subprocess
import sys
import threading

from services.settings_service import SOUND_CHOICES, get_settings

# choice -> kind -> (Windows beep sequence, macOS system sound)
_SOUNDS = {
    "Chime": {"success": ([(880, 120), (1175, 180)], "Glass"), "break": ([(660, 140), (523, 220)], "Glass")},
    "Bell":  {"success": ([(1046, 220), (784, 320)], "Ping"),  "break": ([(784, 200), (659, 300)], "Ping")},
    "Soft":  {"success": ([(523, 160), (659, 220)], "Pop"),    "break": ([(659, 160), (523, 240)], "Pop")},
}
_ERROR = ([(300, 220)], "Basso")


def _play_sound(spec) -> None:
    sequence, mac_sound = spec
    try:
        if sys.platform == "win32":
            import winsound
            for frequency, duration in sequence:
                winsound.Beep(frequency, duration)
        elif sys.platform == "darwin":
            subprocess.run(["afplay", f"/System/Library/Sounds/{mac_sound}.aiff"],
                           check=False, timeout=5, capture_output=True)
        # Other platforms: stay silent rather than write a BEL to stdout.
    except Exception:
        pass


def _play(spec, force: bool = False) -> None:
    try:
        if not force and not get_settings()["sounds"]:
            return
    except Exception:
        return
    threading.Thread(target=_play_sound, args=(spec,), daemon=True).start()


def _chosen(kind: str, choice: str | None = None):
    if choice is None:
        try:
            choice = get_settings()["sound_choice"]
        except Exception:
            choice = "Chime"
    return _SOUNDS.get(choice, _SOUNDS["Chime"])[kind]


def play_success(force: bool = False, choice: str | None = None) -> None:
    _play(_chosen("success", choice), force)


def play_break(force: bool = False, choice: str | None = None) -> None:
    _play(_chosen("break", choice), force)


def play_error(force: bool = False) -> None:
    _play(_ERROR, force)


def preview(choice: str) -> None:
    """Play a sound for the Settings page, even if sounds are switched off."""
    if choice in SOUND_CHOICES:
        play_success(force=True, choice=choice)
