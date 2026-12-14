"""The timer."""
from __future__ import annotations

import math
import time
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox

import customtkinter as ctk

import config
from services import message_service, preset_service, session_service, task_service
from services.notification_service import notify
from services.pomodoro_service import LONG_BREAK, SHORT_BREAK, WORK, PomodoroTimer, PhaseFinished
from services.sound_service import play_break, play_success
from ui import anim, theme
from ui.pages_base import BasePage
from ui.widgets.components import Button, label
from ui.widgets.ring import Ring
from ui.widgets.rotating_text import RotatingText

MODES = (WORK, SHORT_BREAK, LONG_BREAK)
LABELS = {WORK: "Focus", SHORT_BREAK: "Short break", LONG_BREAK: "Long break"}
FROM_LABEL = {v: k for k, v in LABELS.items()}
NO_TASK = "No task selected"


class PomodoroPage(BasePage):
    title = "Pomodoro"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        s = app.settings
        self.timer = PomodoroTimer.from_settings(auto_start=bool(s["auto_start"]))
        self.task_id: int | None = None
        self.task_choices: dict[str, int] = {}
        self._start_state = None
        self._job = None                      # the one pending after() call of the tick loop
        self._pending: list[tuple] = []       # finished phases not yet written to the database
        self._save_error_shown = False

        col = ctk.CTkFrame(self, fg_color="transparent")
        col.pack(expand=True)

        top = ctk.CTkFrame(col, fg_color="transparent")
        top.pack(pady=(4, 12))
        self.mode_picker = ctk.CTkSegmentedButton(
            top, values=[LABELS[m] for m in MODES], command=self._pick_mode, height=34,
            font=theme.font(12, "bold"), corner_radius=10,
            fg_color=theme.pair("surface2"), unselected_color=theme.pair("surface2"),
            unselected_hover_color=theme.pair("surface3"), selected_color=theme.pair("tomato"),
            selected_hover_color=theme.pair("tomato_hi"), text_color=theme.pair("text"))
        self.mode_picker.set(LABELS[WORK])
        self.mode_picker.pack(side="left")
        self._mode_widget_value = LABELS[WORK]

        self.ring = Ring(col, size=280, thickness=15, bg="bg")
        self.ring.pack()

        self.phase_text = RotatingText(
            col, [LABELS[m] for m in MODES], font_size=21, weight="bold", effect="flip", direction="up",
            stagger_duration=0.02, auto=False, bg="bg", rotation_interval=999999, overflow_hidden=False,
            animate=bool(s["animations"]))
        self.phase_text.pack(pady=(10, 2))

        self.status = label(col, "", 12, tone="muted")
        self.status.pack()

        self.task_menu = ctk.CTkOptionMenu(
            col, values=[NO_TASK], width=300, height=36, corner_radius=10, command=self._pick_task,
            fg_color=theme.pair("surface2"), button_color=theme.pair("surface3"),
            button_hover_color=theme.pair("border"), text_color=theme.pair("text"),
            dropdown_fg_color=theme.pair("surface2"), dropdown_text_color=theme.pair("text"),
            dropdown_hover_color=theme.pair("surface3"), font=theme.font(12))
        self.task_menu.pack(pady=(14, 14))

        buttons = ctk.CTkFrame(col, fg_color="transparent")
        buttons.pack()
        self.start_button = Button(buttons, "Start", self.toggle, kind="primary", icon_name="play",
                                   width=150, height=46)
        self.start_button.pack(side="left", padx=5)
        Button(buttons, "Reset", self.reset_timer, kind="ghost", icon_name="reset", width=100, height=46).pack(side="left", padx=5)
        Button(buttons, "Skip", self.skip_phase, kind="ghost", icon_name="skip", width=100, height=46).pack(side="left", padx=5)

        self.cycle = label(col, "", 16, "bold", tone="tomato")
        self.cycle.pack(pady=(16, 0))
        self.today = label(col, "", 11, tone="muted")
        self.today.pack(pady=(2, 0))
        hint = label(col, "Space start/pause   R reset   S skip", 10, tone="faint")
        hint.pack(pady=(10, 0))

        self.preset_menu = ctk.CTkOptionMenu(
            top, values=["Custom"], width=150, height=34, corner_radius=10, command=self._pick_preset,
            fg_color=theme.pair("surface2"), button_color=theme.pair("surface3"),
            button_hover_color=theme.pair("border"), text_color=theme.pair("text"),
            dropdown_fg_color=theme.pair("surface2"), dropdown_text_color=theme.pair("text"),
            dropdown_hover_color=theme.pair("surface3"), font=theme.font(12))
        self.preset_menu.pack(side="left", padx=(12, 0))
        self.refresh_presets()

        self._refresh_today()
        self._after_mode_change(animate=False)
        self._tick()

    # --------------------------------------------------------------- public API

    def toggle(self) -> None:
        self.timer.toggle()
        self._render()
        self.app.refresh_badges()

    def reset_timer(self) -> None:
        if not self._confirm_discard("Resetting"):
            return
        self.timer.reset()
        self._render()
        self.app.refresh_badges()

    def skip_phase(self) -> None:
        if not self._confirm_discard("Skipping"):
            return
        self.timer.skip()
        self._after_mode_change()
        self.app.refresh_badges()

    def has_active_session(self) -> bool:
        """True while a focus session with real progress would be lost by quitting."""
        return self.timer.mode == WORK and self.timer.has_progress

    def confirm_quit(self) -> bool:
        """Ask before the window closes on top of an unfinished focus session."""
        if not self.has_active_session():
            return True
        minutes = int(self.timer.elapsed // 60)
        return messagebox.askyesno(
            "Quit during a focus session?",
            f"You are {minutes} min into a focus session. If you quit now it won't be recorded.\n\nQuit anyway?")

    def _confirm_discard(self, action: str) -> bool:
        if not self.has_active_session():
            return True
        minutes = int(self.timer.elapsed // 60)
        return messagebox.askyesno(
            "Discard this focus session?",
            f"You are {minutes} min into a focus session. {action} will discard it and it won't be recorded.\n\nContinue?")

    def set_current_task(self, task_id, title=None) -> None:
        self.task_id = task_id
        self.refresh_tasks()

    def apply_settings(self) -> None:
        s = self.app.settings
        self.timer.apply_settings(s["work_minutes"], s["short_break"], s["long_break"], s["long_break_every"])
        self.timer.auto_start = bool(s["auto_start"])
        self.phase_text.set_animate(bool(s["animations"]))
        self.refresh_presets()
        self._after_mode_change(animate=False)

    def refresh_presets(self) -> None:
        names = [p.name for p in preset_service.list_presets()]
        current = preset_service.matching_preset() or "Custom"
        self.preset_menu.configure(values=names + (["Custom"] if current == "Custom" else []))
        self.preset_menu.set(current)

    def _pick_preset(self, name: str) -> None:
        if name == "Custom":
            return
        try:
            preset = preset_service.apply_preset(name)
        except ValueError as error:
            self.app.toast(str(error), "error")
            self.refresh_presets()
            return
        self.app.apply_settings()
        note = " It applies from the next phase." if self.timer.state != "idle" else ""
        self.app.toast(f"{preset.name}: {preset.work} min focus, {preset.short} short, {preset.long} long.{note}", "success")

    # ------------------------------------------------------------------ lifecycle

    def on_show(self) -> None:
        self.refresh_tasks()
        self._refresh_today()
        self._render()

    def _refresh_today(self) -> None:
        count = session_service.work_sessions_today()
        self.today.configure(text=f"{count} focus session{'s' if count != 1 else ''} today")

    def refresh_tasks(self) -> None:
        rows = task_service.get_tasks(status="Active")
        self.task_choices = {}
        for task_id, title, *_ in rows:
            name = title if title not in self.task_choices else f"{title} (#{task_id})"
            self.task_choices[name] = task_id
        values = [NO_TASK] + list(self.task_choices)
        self.task_menu.configure(values=values)
        current = next((n for n, i in self.task_choices.items() if i == self.task_id), None)
        if current is None:
            self.task_id = None
        self.task_menu.set(current or NO_TASK)

    def _pick_task(self, name: str) -> None:
        self.task_id = self.task_choices.get(name)

    def _pick_mode(self, display: str) -> None:
        if FROM_LABEL[display] != self.timer.mode and not self._confirm_discard("Switching phase"):
            self.mode_picker.set(LABELS[self.timer.mode])        # put the selector back
            return
        self.timer.set_mode(FROM_LABEL[display])
        self._after_mode_change()
        self.app.refresh_badges()

    # ----------------------------------------------------------------------- loop

    def destroy(self) -> None:
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        super().destroy()

    def _tick(self) -> None:
        self._job = None
        try:
            event = self.timer.tick()
            if event:
                self._phase_finished(event)
            self._flush_pending()
            self._render()
        except tk.TclError:
            return                                   # the window is closing
        except Exception as error:                   # one bad tick must never stop the clock
            self._report(f"Timer error: {error}")
        try:
            self._job = self.after(100 if self.timer.running else 400, self._tick)
        except tk.TclError:
            pass

    def _report(self, message: str) -> None:
        try:
            self.app.toast(message, "error")
        except Exception:
            pass

    def _phase_finished(self, event: PhaseFinished) -> None:
        kind = {WORK: session_service.WORK, SHORT_BREAK: session_service.SHORT_BREAK,
                LONG_BREAK: session_service.LONG_BREAK}[event.finished]
        # If the app was frozen or asleep past the deadline, stamp the session
        # with when it really ended, not when the app noticed.
        ended = datetime.now() - timedelta(seconds=event.overrun)
        task = self.task_id if event.finished == WORK else None
        self._pending.append((event, kind, task, ended))
        self._flush_pending()
        self._after_mode_change()
        self.app.refresh_badges()

    def _flush_pending(self) -> None:
        """Write finished phases to the database; keep them and retry if that fails."""
        while self._pending:
            event, kind, task, ended = self._pending[0]
            try:
                session_service.record_finished(event.minutes, kind, task, ended)
            except Exception as error:
                if not self._save_error_shown:
                    self._save_error_shown = True
                    self._report(f"Couldn't save your session ({error}). FocusFlow will keep trying.")
                return
            self._pending.pop(0)
            self._save_error_shown = False
            self._announce(event)
        self._refresh_today()

    def _announce(self, event: PhaseFinished) -> None:
        s = self.app.settings
        if event.finished == WORK:
            play_success()
            if anim.decorative():
                self.ring.burst()
            message = message_service.finished_message(
                WORK, session_service.work_sessions_today(), s["daily_goal"], bool(s["motivation"]))
            notify("Pomodoro complete", message, kind="focus")
        else:
            play_break()
            message = message_service.finished_message(event.finished, 0, 0)
            notify("Break finished", message, kind="break")
        self.app.toast(message, "success")

    # -------------------------------------------------------------------- display

    def _after_mode_change(self, animate: bool = True) -> None:
        mode = self.timer.mode
        self.ring.set_colors(mode)
        self.mode_picker.set(LABELS[mode])
        self.phase_text.jump_to(MODES.index(mode)) if animate else None
        token = {WORK: "tomato", SHORT_BREAK: "leaf", LONG_BREAK: "sky"}[mode]
        self.cycle.configure(text_color=theme.pair(token))
        self._render()

    def _render(self) -> None:
        t = self.timer
        secs = t.seconds_left
        glow = 0.55 + 0.45 * math.sin(time.time() * math.tau / 3.0) if t.running else 0.0
        self.ring.set_progress(t.progress, glow)
        self.ring.set_text(f"{secs // 60:02d}:{secs % 60:02d}",
                           f"Session {t.cycle_position + 1} of {t.long_break_every}" if t.mode == WORK else "Recharge")

        state = (t.state, t.mode)
        if state != self._start_state:
            self._start_state = state
            if t.running:
                self.start_button.configure(text="Pause")
                self.start_button.configure(image=self._icon("pause"))
            else:
                self.start_button.configure(text="Resume" if t.paused else "Start")
                self.start_button.configure(image=self._icon("play"))
            self.status.configure(text={"running": "In progress", "paused": "Paused",
                                        "idle": "Ready when you are"}[t.state])

        interval = t.long_break_every
        if interval <= 8:
            done = t.cycle_position
            self.cycle.configure(text="  ".join("●" if i < done else "○" for i in range(interval)))
        else:
            self.cycle.configure(text=f"{t.cycle_position} / {interval} to long break")
        if t.running:
            self.app.title(f"{secs // 60:02d}:{secs % 60:02d}  {LABELS[t.mode]} · {config.APP_NAME}")
        elif self.app.title() != config.APP_NAME:
            self.app.title(config.APP_NAME)

    @staticmethod
    def _icon(name: str):
        from ui.widgets.components import icon
        return icon(name, 16, "on_tomato")
