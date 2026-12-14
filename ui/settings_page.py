"""Settings.  Switches apply immediately; timer values are saved with a button."""
from __future__ import annotations

import os
import subprocess
import sys
from tkinter import filedialog, messagebox

import customtkinter as ctk

import config
from services import backup_service, data_service, export_service, preset_service
from services.backup_service import BackupError
from services.notification_service import is_available, notify
from services.settings_service import MOTION_LEVELS, SOUND_CHOICES, get_settings, update_settings
from services.sound_service import preview as preview_sound
from ui import theme
from ui.pages_base import BasePage
from ui.tasks_page import entry, menu
from ui.widgets.components import Button, Card, Stepper, heading, label
from ui.widgets.cursor_fx import CursorFX

SHORTCUTS = [("Ctrl + K", "Command palette"), ("Ctrl + 1 … 8", "Switch page"), ("Ctrl + N", "New task"),
             ("Space", "Start / pause timer"), ("R", "Reset timer phase"), ("S", "Skip to next phase")]


class SettingsPage(BasePage):
    title = "Settings"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        body = self.scroller()
        s = get_settings()

        # ---- appearance -----------------------------------------------------------
        card = self._section(body, "Appearance", "Theme and motion.")
        row = self._row(card, "Theme")
        self.theme_picker = ctk.CTkSegmentedButton(
            row, values=["Dark", "Light", "System"], command=lambda v: self._apply(theme=v), height=34,
            corner_radius=10, font=theme.font(12, "bold"), fg_color=theme.pair("surface2"),
            unselected_color=theme.pair("surface2"), unselected_hover_color=theme.pair("surface3"),
            selected_color=theme.pair("tomato"), selected_hover_color=theme.pair("tomato_hi"),
            text_color=theme.pair("text"))
        self.theme_picker.set(s["theme"])
        self.theme_picker.pack(side="right")
        self.anim_switch = self._switch(card, "Animations", "Dock magnification, text effects and transitions.",
                                        s["animations"], lambda v: self._apply(animations=v))
        row = self._row(card, "Motion level")
        self.motion_menu = menu(row, ["Full", "Reduced"], 130, command=lambda v: self._apply(motion=v))
        self.motion_menu.set("Reduced" if s["motion"] == "Reduced" else "Full")
        self.motion_menu.pack(side="right")
        label(card, "Reduced keeps short transitions but drops confetti, the cursor trail and cycling words. "
                    "Turn Animations off for none at all.", 11, tone="muted", anchor="w", wraplength=700,
              justify="left").pack(anchor="w", padx=20, pady=(0, 6))
        supported = CursorFX.supported()
        self.cursor_switch = self._switch(
            card, "Cursor effects", "A glowing trail, magnetic ring and click ripples." if supported
            else "Available on Windows only.", s["cursor_fx"] and supported, lambda v: self._apply(cursor_fx=v))
        if not supported:
            self.cursor_switch.configure(state="disabled")

        # ---- timer ----------------------------------------------------------------
        card = self._section(body, "Timer", "Durations are in minutes. Changes apply to the next phase.")
        self.steppers = {}
        for key, name, low, high, suffix in (("work_minutes", "Focus", 1, 180, " min"), ("short_break", "Short break", 1, 60, " min"),
                                             ("long_break", "Long break", 1, 120, " min"),
                                             ("long_break_every", "Long break after", 1, 30, " sessions"),
                                             ("daily_goal", "Daily goal", 1, 24, " sessions"),
                                             ("weekly_goal", "Weekly goal", 1, 168, " sessions")):
            row = self._row(card, name)
            stepper = Stepper(row, s[key], low, high, suffix)
            stepper.pack(side="right")
            self.steppers[key] = stepper
        self.auto_switch = self._switch(card, "Start the next phase automatically",
                                        "Roll from focus into break (and back) without pressing Start.",
                                        s["auto_start"], lambda v: self._apply(auto_start=v))
        Button(card, "Save timer settings", self.save_timer, kind="primary", width=190).pack(anchor="w", padx=20, pady=(6, 10))

        # ---- presets ---------------------------------------------------------------
        row = self._row(card, "Preset")
        self.preset_picker = menu(row, ["Custom"], 210, command=self._apply_preset)
        self.preset_picker.pack(side="right")
        row = self._row(card, "Save the numbers above as a preset")
        Button(row, "Save", self.save_preset, kind="ghost", width=80).pack(side="right")
        self.preset_name = entry(row, "Preset name", 170)
        self.preset_name.pack(side="right", padx=8)
        row = self._row(card, "Delete one of your presets")
        Button(row, "Delete", self.delete_preset, kind="danger", width=90).pack(side="right")
        self.preset_note = label(card, "", 11, tone="muted", anchor="w")
        self.preset_note.pack(anchor="w", padx=20, pady=(0, 14))
        self._load_presets()

        # ---- notifications --------------------------------------------------------
        card = self._section(body, "Notifications", "Alerts when a session or break ends.")
        self.notify_switch = self._switch(card, "Desktop notifications",
                                          "Shown by your system." if is_available() else
                                          "Install the optional 'plyer' package to enable these.",
                                          s["notifications"], lambda v: self._apply(notifications=v))
        self.notify_focus_switch = self._switch(card, "When a focus session ends", "Needs desktop notifications on.",
                                                s["notify_focus"], lambda v: self._apply(notify_focus=v))
        self.notify_break_switch = self._switch(card, "When a break ends", "Needs desktop notifications on.",
                                                s["notify_break"], lambda v: self._apply(notify_break=v))
        self.sound_switch = self._switch(card, "Sound", "A short sound when a phase ends.", s["sounds"],
                                         lambda v: self._apply(sounds=v))
        row = self._row(card, "Sound")
        self.sound_menu = menu(row, list(SOUND_CHOICES), 130, command=self._pick_sound)
        self.sound_menu.set(s["sound_choice"])
        self.sound_menu.pack(side="right")
        self.motivation_switch = self._switch(
            card, "Encouraging messages", "Adds a short line to the message when you finish a session.",
            s["motivation"], lambda v: self._apply(motivation=v))
        tests = ctk.CTkFrame(card, fg_color="transparent")
        tests.pack(anchor="w", padx=20, pady=(4, 18))
        Button(tests, "Test sound", lambda: preview_sound(self.sound_menu.get()), kind="ghost", width=120).pack(side="left")
        Button(tests, "Test notification", lambda: notify("FocusFlow", "This is a test notification.", force=True),
               kind="ghost", width=160).pack(side="left", padx=8)

        # ---- data -----------------------------------------------------------------
        card = self._section(body, "Your data", f"Stored locally in {config.DB_PATH}")
        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(anchor="w", padx=20, pady=(0, 18))
        Button(actions, "Export sessions", lambda: self._export(export_service.export_sessions_csv, "focusflow_sessions.csv"),
               kind="ghost", icon_name="download", width=160).pack(side="left")
        Button(actions, "Export tasks", lambda: self._export(export_service.export_tasks_csv, "focusflow_tasks.csv"),
               kind="ghost", icon_name="download", width=140).pack(side="left", padx=8)
        Button(actions, "Open data folder", self.open_folder, kind="ghost", icon_name="folder", width=160).pack(side="left")
        Button(actions, "Reset all data…", self.reset_data, kind="danger", icon_name="trash", width=160).pack(side="left", padx=8)

        # ---- backup & recovery --------------------------------------------------------
        card = self._section(
            body, "Backup & recovery",
            "Back up before big changes. Restoring replaces your current data, but FocusFlow saves a copy of it first. "
            f"Backups are kept in {config.backup_dir()}")
        self.auto_backup_switch = self._switch(
            card, "Automatic daily backup", "Keeps the 7 most recent automatic backups. Manual backups are never deleted.",
            s["auto_backup"], lambda v: self._apply(auto_backup=v))
        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(anchor="w", padx=20, pady=(4, 6))
        Button(actions, "Back up now", self.backup_now, kind="primary", icon_name="download", width=150).pack(side="left")
        Button(actions, "Restore from file…", self.restore_backup, kind="ghost", icon_name="history", width=180).pack(side="left", padx=8)
        Button(actions, "Open backups folder", self.open_backups, kind="ghost", icon_name="folder", width=190).pack(side="left")
        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(anchor="w", padx=20, pady=(0, 8))
        Button(actions, "Export all data (JSON)", self.export_json, kind="ghost", icon_name="download", width=210).pack(side="left")
        Button(actions, "Import data (JSON)…", self.import_json, kind="ghost", icon_name="plus", width=200).pack(side="left", padx=8)
        self.backup_list = ctk.CTkFrame(card, fg_color="transparent")
        self.backup_list.pack(fill="x", padx=20, pady=(0, 16))
        self._load_backups()

        # ---- shortcuts ------------------------------------------------------------
        card = self._section(body, "Keyboard shortcuts", "")
        for keys, what in SHORTCUTS:
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=20, pady=2)
            label(row, keys, 12, "bold", tone="tomato", anchor="w", width=130).pack(side="left")
            label(row, what, 12, tone="muted", anchor="w").pack(side="left")
        ctk.CTkFrame(card, height=14, fg_color="transparent").pack()

    # ---------------------------------------------------------------- layout helpers

    def _section(self, parent, title: str, hint: str) -> Card:
        card = Card(parent)
        card.pack(fill="x", pady=(0, 14))
        heading(card, title, 16).pack(anchor="w", padx=20, pady=(16, 0))
        if hint:
            label(card, hint, 11, tone="muted", anchor="w", wraplength=760, justify="left").pack(anchor="w", padx=20, pady=(0, 10))
        return card

    def _row(self, card, name: str) -> ctk.CTkFrame:
        """A "label on the left" row; build the control with the returned frame as parent."""
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=5)
        label(row, name, 13, anchor="w").pack(side="left")
        return row

    def _switch(self, card, title: str, hint: str, value, command) -> ctk.CTkSwitch:
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=6)
        text = ctk.CTkFrame(row, fg_color="transparent")
        text.pack(side="left")
        label(text, title, 13, anchor="w").pack(anchor="w")
        label(text, hint, 11, tone="muted", anchor="w").pack(anchor="w")
        switch = ctk.CTkSwitch(row, text="", width=46, progress_color=theme.pair("tomato"),
                               fg_color=theme.pair("surface3"), button_color=theme.pair("text"))
        switch.configure(command=lambda: command(switch.get()))
        switch.select() if value else switch.deselect()
        switch.pack(side="right")
        return switch

    # -------------------------------------------------------------------- behaviour

    def _apply(self, **changes) -> None:
        try:
            update_settings(**changes)
        except ValueError as error:
            self.app.toast(str(error), "error")
            return
        self.app.apply_settings()
        s = get_settings()
        self.motion_menu.set("Reduced" if s["motion"] == "Reduced" else "Full")

    def save_timer(self) -> None:
        try:
            update_settings(**{key: stepper.get() for key, stepper in self.steppers.items()})
        except ValueError as error:
            self.app.toast(str(error), "error")
            return
        self.app.apply_settings()
        self._load_presets()
        self.app.toast("Timer settings saved", "success")

    def _export(self, writer, name: str) -> None:
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV file", "*.csv")], initialfile=name)
        if path:
            try:
                count = writer(path)
            except OSError as error:
                self.app.toast(f"Couldn't save the file: {error.strerror or error}", "error")
                return
            self.app.toast(f"Exported {count} rows", "success")

    def open_folder(self) -> None:
        folder = data_service.data_folder()
        try:
            if sys.platform == "win32":
                os.startfile(folder)                                    # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.run(["open", folder], check=False)
            else:
                subprocess.run(["xdg-open", folder], check=False)
        except Exception as error:
            self.app.toast(f"Couldn't open the folder: {error}", "error")

    def reset_data(self) -> None:
        if self.app.pomodoro.has_active_session():
            messagebox.showinfo("Focus session running", "Finish or reset the running focus session first.")
            return
        if not messagebox.askyesno("Reset all data", "Delete every task and every logged session?\n"
                                   "Your settings and presets are kept.\n\n"
                                   "A backup is saved first, so you can restore it from this page."):
            return
        try:
            saved = data_service.reset_all_data()
        except BackupError as error:
            messagebox.showerror("Nothing was deleted", str(error))
            return
        self.app.reload_after_data_change()
        self._load_backups()
        self.app.toast(f"All tasks and sessions deleted. Backup: {saved.name if saved else 'none'}", "info")

    # ------------------------------------------------------------------ presets

    def _load_presets(self) -> None:
        names = [p.name for p in preset_service.list_presets()]
        current = preset_service.matching_preset() or "Custom"
        self.preset_picker.configure(values=names + (["Custom"] if current == "Custom" else []))
        self.preset_picker.set(current)
        custom = [p.name for p in preset_service.list_presets() if not p.builtin]
        self.preset_note.configure(text=("Your presets: " + ", ".join(custom)) if custom else
                                   "Built-in presets can't be deleted. Your own appear here.")

    def _apply_preset(self, name: str) -> None:
        if name == "Custom":
            return
        try:
            preset = preset_service.apply_preset(name)
        except ValueError as error:
            self.app.toast(str(error), "error")
            return
        for key, value in (("work_minutes", preset.work), ("short_break", preset.short),
                           ("long_break", preset.long), ("long_break_every", preset.every)):
            self.steppers[key].set(value)
        self.app.apply_settings()
        self._load_presets()
        self.app.toast(f"Preset “{preset.name}” applied", "success")

    def save_preset(self) -> None:
        try:
            preset = preset_service.save_preset(
                self.preset_name.get(), self.steppers["work_minutes"].get(), self.steppers["short_break"].get(),
                self.steppers["long_break"].get(), self.steppers["long_break_every"].get())
        except ValueError as error:
            self.app.toast(str(error), "error")
            return
        update_settings(active_preset=preset.name)
        self.preset_name.delete(0, "end")
        self._load_presets()
        self.app.pomodoro.refresh_presets()
        self.app.toast(f"Preset “{preset.name}” saved", "success")

    def delete_preset(self) -> None:
        name = self.preset_picker.get()
        if name == "Custom" or any(p.name == name and p.builtin for p in preset_service.list_presets()):
            self.app.toast("Choose one of your own presets in the list first.", "info")
            return
        if not messagebox.askyesno("Delete preset", f"Delete the preset “{name}”? Your current timer numbers stay as they are."):
            return
        preset_service.delete_preset(name)
        self._load_presets()
        self.app.pomodoro.refresh_presets()
        self.app.toast(f"Preset “{name}” deleted", "info")

    def _pick_sound(self, choice: str) -> None:
        self._apply(sound_choice=choice)
        preview_sound(choice)

    # --------------------------------------------------------- backup & recovery

    def _load_backups(self) -> None:
        for widget in self.backup_list.winfo_children():
            widget.destroy()
        backups = backup_service.list_backups()[:5]
        if not backups:
            label(self.backup_list, "No backups yet. Press “Back up now” to make one.", 11, tone="muted").pack(anchor="w")
            return
        label(self.backup_list, "Most recent backups", 11, "bold", tone="muted").pack(anchor="w", pady=(0, 2))
        for info in backups:
            label(self.backup_list, f"{info.modified:%Y-%m-%d %H:%M}   ·   {info.kind}   ·   {info.size // 1024 or 1} KB",
                  11, tone="muted", anchor="w").pack(anchor="w")

    def backup_now(self) -> None:
        try:
            path = backup_service.create_backup("manual")
        except BackupError as error:
            messagebox.showerror("Backup failed", str(error))
            return
        self._load_backups()
        self.app.toast(f"Backup saved: {path.name}", "success")

    def restore_backup(self) -> None:
        if self.app.pomodoro.has_active_session():
            messagebox.showinfo("Focus session running", "Finish or reset the running focus session before restoring.")
            return
        path = filedialog.askopenfilename(
            title="Choose a FocusFlow backup", initialdir=str(config.backup_dir()) if config.backup_dir().is_dir() else None,
            filetypes=[("FocusFlow backup", "*.db"), ("All files", "*.*")])
        if not path:
            return
        check = backup_service.validate_database(path)
        if not check.ok:
            messagebox.showerror("This file can't be restored", check.error)
            return
        if not messagebox.askyesno(
                "Restore this backup?",
                f"This replaces ALL your current tasks, sessions and settings with the backup's "
                f"({check.tasks} tasks, {check.sessions} sessions).\n\n"
                "A safety copy of your current data is saved first.\n\nRestore now?"):
            return
        try:
            result = backup_service.restore_backup(path)
        except BackupError as error:
            messagebox.showerror("Restore failed", str(error))
            return
        self.app.reload_after_data_change()
        self._load_backups()
        saved = f" Previous data saved as {result.safety_backup.name}." if result.safety_backup else ""
        self.app.toast(f"Restored {result.tasks} tasks and {result.sessions} sessions.{saved}", "success")

    def export_json(self) -> None:
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON file", "*.json")],
                                            initialfile="focusflow_export.json")
        if not path:
            return
        try:
            counts = backup_service.export_json(path)
        except BackupError as error:
            messagebox.showerror("Export failed", str(error))
            return
        self.app.toast(f"Exported {counts['tasks']} tasks and {counts['sessions']} sessions", "success")

    def import_json(self) -> None:
        path = filedialog.askopenfilename(title="Choose a FocusFlow export",
                                          filetypes=[("JSON file", "*.json"), ("All files", "*.*")])
        if not path:
            return
        if not messagebox.askyesno(
                "Import data?", "This adds the tasks, sessions and presets in the file to your data.\n"
                "Nothing you already have is changed or deleted, and items that are already present are skipped.\n\n"
                "A safety copy of your current data is saved first. Continue?"):
            return
        try:
            result = backup_service.import_json(path)
        except BackupError as error:
            messagebox.showerror("Import failed", str(error))
            return
        self.app.reload_after_data_change()
        self._load_backups()
        self.app.toast(f"Imported {result.tasks} tasks, {result.sessions} sessions "
                       f"({result.skipped} already present)", "success")

    def open_backups(self) -> None:
        folder = config.backup_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(folder)                                    # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.run(["open", folder], check=False)
            else:
                subprocess.run(["xdg-open", folder], check=False)
        except Exception as error:
            self.app.toast(f"Couldn't open the folder: {error}", "error")
