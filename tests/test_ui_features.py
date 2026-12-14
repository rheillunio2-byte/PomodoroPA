"""Headless UI checks for the FocusFlow 2.1 features (fake Tk; no display, no rendering).

These prove the wiring runs and touches the database correctly.  They say
nothing about how the interface *looks*; see README "Testing".
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, timedelta
from unittest import mock

from tests import fake_tk
from tests.test_ui_smoke import UITestCase, ev


def timer_page(app, minutes=1):
    page = app.pomodoro
    page.timer._clock = lambda: fake_tk.CLOCK["now"]
    page.timer.apply_settings(minutes, 1, 1, 2)
    page.timer.auto_start = False
    return page


class TimerSafetyTests(UITestCase):

    def answer(self, value):
        from ui import pomodoro_page
        return mock.patch.object(pomodoro_page.messagebox, "askyesno", return_value=value)

    def test_reset_and_skip_ask_before_discarding_a_running_focus_session(self):
        page = timer_page(self.app)
        page.toggle(); fake_tk.pump(20, 0.25)
        with self.answer(False) as ask:
            page.reset_timer(); page.skip_phase()
            self.assertEqual(ask.call_count, 2)
        self.assertTrue(page.timer.running)
        self.assertEqual(page.timer.mode, "Work")
        with self.answer(True):
            page.reset_timer()
        self.assertEqual(page.timer.state, "idle")

    def test_no_prompt_when_nothing_would_be_lost(self):
        page = timer_page(self.app)
        with self.answer(False) as ask:
            page.reset_timer()                      # idle: nothing to lose
            page.skip_phase()
            self.assertEqual(ask.call_count, 0)

    def test_declined_mode_switch_restores_the_selector(self):
        page = timer_page(self.app)
        page.toggle(); fake_tk.pump(20, 0.25)
        with self.answer(False):
            page._pick_mode("Long break")
        self.assertEqual(page.timer.mode, "Work")
        self.assertEqual(page.mode_picker.get(), "Focus")
        self.assertTrue(page.timer.running)

    def test_breaks_can_be_skipped_without_a_prompt(self):
        page = timer_page(self.app)
        page.timer.set_mode("Short Break"); page.timer.start(); fake_tk.pump(10, 0.25)
        with self.answer(False) as ask:
            page.skip_phase()
            self.assertEqual(ask.call_count, 0)

    def test_closing_the_window_mid_session_asks_first(self):
        page = timer_page(self.app)
        page.toggle(); fake_tk.pump(20, 0.25)
        with self.answer(False):
            with mock.patch.object(self.app, "destroy") as destroy:
                self.app._close()
                destroy.assert_not_called()
        with self.answer(True):
            with mock.patch.object(self.app, "destroy") as destroy:
                self.app._close()
                destroy.assert_called_once()

    def test_closing_when_idle_does_not_ask(self):
        with mock.patch("ui.pomodoro_page.messagebox.askyesno") as ask, mock.patch.object(self.app, "destroy"):
            self.app._close()
            ask.assert_not_called()

    def test_finished_session_is_stamped_with_when_it_really_ended(self):
        from services import session_service
        page = timer_page(self.app)
        page.toggle()
        fake_tk.CLOCK["now"] += 60 + 30             # the window was frozen for 30 s past the 60 s deadline
        page._tick()
        with session_service.db.connect() as conn:
            row = conn.execute("SELECT completed_at FROM sessions").fetchone()
        stamp = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")
        self.assertLess(abs((datetime.now() - timedelta(seconds=30)) - stamp).total_seconds(), 3)

    def test_a_failed_save_is_kept_and_retried_without_duplicates(self):
        from services import session_service, task_service
        task_id = task_service.add_task("T", "Work", "Low", "")
        page = timer_page(self.app)
        page.refresh_tasks(); page._pick_task("T")
        calls = {"n": 0}
        real = session_service.record_finished

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] <= 2:            # fails in the tick that finishes the phase, and its immediate retry
                raise OSError("database is locked")
            return real(*args, **kwargs)

        with mock.patch.object(session_service, "record_finished", side_effect=flaky):
            page.toggle()
            fake_tk.CLOCK["now"] += 61                  # the phase is over
            page._tick()                                # finish -> the save fails
            self.assertEqual(len(page._pending), 1)
            self.assertEqual(session_service.work_sessions_today(), 0)
            self.assertEqual(len(page._pending), 1)     # still safe in memory
            page._tick()                                # a later tick retries and succeeds
        self.assertEqual(calls["n"], 3)
        self.assertEqual(page._pending, [])
        page._tick(); page._tick()                      # further ticks must not save it again
        self.assertEqual(session_service.work_sessions_today(), 1)
        self.assertEqual(task_service.get_task(task_id)[6], 1)

    def test_a_crash_inside_one_tick_does_not_stop_the_clock(self):
        page = timer_page(self.app)
        with mock.patch.object(page.timer, "tick", side_effect=RuntimeError("boom")):
            page._tick()
        self.assertIsNotNone(page._job)             # the next tick is still scheduled

    def test_destroying_the_page_cancels_its_pending_tick(self):
        page = timer_page(self.app)
        job = page._job
        self.assertIsNotNone(job)
        with mock.patch("customtkinter.CTkFrame.destroy"):      # the fake's widget-tree teardown is not under test
            page.destroy()
        self.assertIsNone(page._job)
        self.assertFalse(any(p[1] == job for p in fake_tk._pending))

    def test_exactly_one_tick_loop_after_many_pause_resume_cycles(self):
        page = timer_page(self.app, minutes=5)
        for _ in range(6):
            page.toggle(); fake_tk.pump(1, 0.1)
        ticks = [p for p in fake_tk._pending if getattr(p[2], "__self__", None) is page and p[2].__name__ == "_tick"]
        self.assertEqual(len(ticks), 1)

    def test_picking_a_preset_changes_the_timer(self):
        page = self.app.pomodoro
        page._pick_preset("Deep work")
        self.assertEqual((page.timer.work_minutes, page.timer.break_minutes, page.timer.long_break_minutes), (50, 10, 30))
        self.assertEqual(page.preset_menu.get(), "Deep work")

    def test_session_message_uses_goal_and_motivation_setting(self):
        from services.settings_service import update_settings
        update_settings(daily_goal=1, motivation=1); self.app.apply_settings()
        page = timer_page(self.app)
        with mock.patch.object(self.app, "toast") as toast:
            page.toggle(); fake_tk.CLOCK["now"] += 61; page._tick()
        message = toast.call_args[0][0]
        self.assertIn("daily goal", message)
        self.assertGreater(len(message), len("Focus session complete. That's your daily goal: 1 of 1!"))   # encouragement appended


class SettingsBackupUITests(UITestCase):

    def test_backup_restore_roundtrip_through_the_settings_page(self):
        from services import backup_service, task_service
        page = self.app.page("Settings")
        task_service.add_task("keep", "Work", "Low", "")
        page.backup_now()
        backup = backup_service.list_backups()[0].path
        task_service.add_task("later", "Work", "Low", "")
        fake_tk.FILE["open_path"] = str(backup)
        page.restore_backup()
        self.assertEqual([t[1] for t in task_service.get_tasks()], ["keep"])
        self.assertTrue([b for b in backup_service.list_backups() if b.kind == "before-restore"])

    def test_restore_is_blocked_while_a_focus_session_is_running(self):
        from services import task_service
        page = self.app.page("Settings")
        timer = timer_page(self.app)
        timer.toggle(); fake_tk.pump(20, 0.25)
        task_service.add_task("x", "Work", "Low", "")
        fake_tk.FILE["open_path"] = "/never/used.db"
        with mock.patch("ui.settings_page.filedialog.askopenfilename") as dialog:
            page.restore_backup()
            dialog.assert_not_called()

    def test_declined_restore_confirmation_changes_nothing(self):
        from services import backup_service, task_service
        page = self.app.page("Settings")
        task_service.add_task("keep", "Work", "Low", "")
        page.backup_now()
        task_service.add_task("later", "Work", "Low", "")
        fake_tk.FILE["open_path"] = str(backup_service.list_backups()[0].path)
        with mock.patch("ui.settings_page.messagebox.askyesno", return_value=False):
            page.restore_backup()
        self.assertEqual(len(task_service.get_tasks()), 2)

    def test_restoring_a_corrupt_file_shows_an_error_and_keeps_data(self):
        from services import task_service
        page = self.app.page("Settings")
        task_service.add_task("keep", "Work", "Low", "")
        with tempfile.TemporaryDirectory() as folder:
            bad = os.path.join(folder, "bad.db")
            with open(bad, "wb") as handle:
                handle.write(b"junk" * 100)
            fake_tk.FILE["open_path"] = bad
            with mock.patch("ui.settings_page.messagebox.showerror") as error:
                page.restore_backup()
                error.assert_called_once()
        self.assertEqual(len(task_service.get_tasks()), 1)

    def test_json_export_then_import_through_the_ui(self):
        from services import task_service
        page = self.app.page("Settings")
        task_service.add_task("portable", "Work", "Low", "")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "e.json")
            fake_tk.FILE["path"] = path
            page.export_json()
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["format"], "focusflow-export")
            fake_tk.FILE["open_path"] = path
            page.import_json()
        self.assertEqual(len(task_service.get_tasks()), 1)          # already present: skipped, not duplicated

    def test_reset_is_cancelled_with_a_message_if_the_backup_fails(self):
        from services import task_service
        from services.backup_service import BackupError
        page = self.app.page("Settings")
        task_service.add_task("x", "Work", "Low", "")
        with mock.patch("services.data_service.create_backup", side_effect=BackupError("disk full")), \
                mock.patch("ui.settings_page.messagebox.showerror") as error:
            page.reset_data()
            error.assert_called_once()
        self.assertEqual(len(task_service.get_tasks()), 1)

    def test_preset_save_apply_delete_and_new_controls(self):
        from services import preset_service
        from services.settings_service import get_settings
        page = self.app.page("Settings")
        page.steppers["work_minutes"].set(33)
        page.preset_name._text = "Mine"
        page.save_preset()
        self.assertEqual(preset_service.find_preset("Mine").work, 33)
        page._apply_preset("Classic")
        self.assertEqual(page.steppers["work_minutes"].get(), 25)
        page.preset_picker.set("Mine")
        page.delete_preset()
        self.assertIsNone(preset_service.find_preset("Mine"))
        page.sound_menu.set("Bell")
        with mock.patch("ui.settings_page.preview_sound"):
            page._pick_sound("Bell")
        page.steppers["weekly_goal"].set(9)
        page.save_timer()
        s = get_settings()
        self.assertEqual((s["sound_choice"], s["weekly_goal"]), ("Bell", 9))
        page.motivation_switch.toggle_to(1); page.notify_break_switch.toggle_to(0)
        self.assertEqual((get_settings()["motivation"], get_settings()["notify_break"]), (1, 0))

    def test_reduced_motion_drops_decorative_effects_but_keeps_transitions(self):
        from ui import anim
        page = self.app.page("Settings")
        page.motion_menu.set("Reduced"); page._apply(motion="Reduced")
        self.assertTrue(anim.enabled())
        self.assertFalse(anim.decorative())
        page._apply(motion="Full")
        self.assertTrue(anim.decorative())
        page.anim_switch.toggle_to(0)
        self.assertEqual(anim.level(), "Off")
        page.anim_switch.toggle_to(1)

    def test_reduced_motion_shortens_tweens(self):
        from ui import anim
        anim.set_level("Reduced")
        done = []
        anim.tween(self.app, 1.0, lambda t: None, on_done=lambda: done.append(1))
        fake_tk.pump(0.6)
        self.assertEqual(done, [1])                              # a 1 s tween finishes in 0.5 s
        anim.set_level("Full")


class PagesUITests(UITestCase):

    def test_task_editor_notes_checklist_repeat_and_save(self):
        from services import task_service as T
        tid = T.add_task("Plan", "Work", "High", "2026-12-20")
        page = self.app.page("Tasks")
        self.app.show_page("Tasks")
        page.edit_task(T.get_tasks()[0])           # builds the dialog without errors
        T.add_subtask(tid, "step"); page.load_tasks()
        self.assertEqual(page._checks[tid], (0, 1))

    def test_filters_sort_and_empty_states(self):
        from services import task_service as T
        T.add_task("late", "Work", "Low", (date.today() - timedelta(days=2)).isoformat())
        T.add_task("fine", "Work", "High", "")
        page = self.app.page("Tasks"); self.app.show_page("Tasks")
        page.status.set("Overdue"); page.load_tasks()
        self.assertEqual(len(page.container.winfo_children()), 1)
        page.status.set("All")
        for name in ("Due date", "Title", "Newest", "Most sessions"):
            page.sort_menu.set(f"Sort: {name}"); page.load_tasks()
        page.search_entry._text = "zzz"; page.load_tasks()
        page.search_entry._text = ""; page.status.set("Overdue"); T.complete_task(1); page.load_tasks()

    def test_completing_a_repeating_task_from_the_list_creates_the_next(self):
        from services import task_service as T
        tid = T.add_task("Water plants", "Personal", "Low", date.today().isoformat(), recurrence="daily")
        page = self.app.page("Tasks"); self.app.show_page("Tasks")
        page.toggle_done(tid, False)
        self.assertEqual([r[1] for r in T.get_tasks(status="Active")], ["Water plants"])
        self.assertEqual(T.get_tasks(status="Active")[0][4], (date.today() + timedelta(days=1)).isoformat())

    def test_history_date_range_and_invalid_dates(self):
        from services import session_service as S
        S.save_session(25, "Work", None, datetime(2026, 12, 1, 9, 0, 0))
        S.save_session(25, "Work", None, datetime(2026, 12, 9, 9, 0, 0))
        page = self.app.page("History"); self.app.show_page("History")
        import ui.history_page as history_module
        with mock.patch.object(history_module, "get_history", wraps=history_module.get_history) as spy:
            page.date_from._text = "2026-12-05"; page.load_history()
        self.assertEqual(spy.call_args.kwargs["date_from"], "2026-12-05")
        self.assertEqual(len(history_module.get_history(date_from="2026-12-05")), 1)
        page.date_from._text = "banana"; page.load_history()
        self.assertIn("date", page.date_error.cget("text"))
        page.date_from._text = "2026-12-09"; page.date_to._text = "2026-12-01"; page.load_history()
        self.assertIn("after", page.date_error.cget("text"))
        page.clear_dates()
        self.assertEqual(page.date_error.cget("text"), "")
        with tempfile.TemporaryDirectory() as folder:
            fake_tk.FILE["path"] = os.path.join(folder, "h.csv")
            page.export_view()
            self.assertTrue(os.path.exists(fake_tk.FILE["path"]))

    def test_calendar_toggle_completes_and_reopens(self):
        from services import task_service as T
        tid = T.add_task("Due today", "Work", "Low", date.today().isoformat())
        page = self.app.page("Calendar"); self.app.show_page("Calendar")
        page.go_today()
        page._toggle(tid, False)
        self.assertEqual(T.get_task(tid)[5], 1)
        page._toggle(tid, True)
        self.assertEqual(T.get_task(tid)[5], 0)

    def test_calendar_steps_across_year_boundaries_in_any_direction(self):
        page = self.app.page("Calendar"); self.app.show_page("Calendar")
        page.grid_widget.set_month(2026, 1)
        page.step(-1); self.assertEqual((page.grid_widget.year, page.grid_widget.month), (2025, 12))
        page.step(-13); self.assertEqual((page.grid_widget.year, page.grid_widget.month), (2024, 11))
        page.step(14); self.assertEqual((page.grid_widget.year, page.grid_widget.month), (2026, 1))
        page.step(1); page.step(1); self.assertEqual(page.grid_widget.month, 3)

    def test_dashboard_and_statistics_render_with_data_and_export_summary(self):
        from services import session_service as S, task_service as T
        T.add_task("Due", "Work", "High", date.today().isoformat())
        for d in range(12):
            S.save_session(25, "Work", None, datetime.now() - timedelta(days=d))
        for name in ("Dashboard", "Statistics"):
            self.app.show_page(name); fake_tk.pump(1.0)
        stats = self.app.page("Statistics")
        for rng in ("Today", "Week", "Month", "All"):
            stats._set_range(rng); fake_tk.pump(0.5)
        with tempfile.TemporaryDirectory() as folder:
            fake_tk.FILE["path"] = os.path.join(folder, "s.md")
            stats.export_summary()
            with open(fake_tk.FILE["path"], encoding="utf-8") as handle:
                self.assertIn("Focus sessions", handle.read())

    def test_dashboard_and_statistics_render_with_an_empty_database(self):
        for name in ("Dashboard", "Statistics", "History", "Calendar", "Tasks"):
            self.app.show_page(name); fake_tk.pump(0.6)

    def test_data_reload_refreshes_current_page_after_restore(self):
        self.app.show_page("Tasks")
        self.app.reload_after_data_change()

    def test_focus_by_category_donut_is_labelled_in_minutes_not_tasks(self):
        # Found in a real-Tk screenshot: the centre of this donut read "375 tasks" for 375 minutes.
        stats = self.app.page("Statistics"); self.app.show_page("Statistics")
        self.assertEqual(stats.focus_donut.centre_label, "minutes")
        self.assertEqual(stats.donut.centre_label, "tasks")
        self.assertIn("focus time", stats.focus_donut.empty_text.lower())
