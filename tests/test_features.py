"""Service-level tests for FocusFlow 2.1 (headless, temporary databases, mock clocks)."""
from __future__ import annotations

import csv
import json
import os
import sqlite3
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from tests.helpers import DatabaseTestCase
from tests.test_services import FakeClock


# ----------------------------------------------------------------------------- timer

class TimerTests(unittest.TestCase):

    def make(self, **kw):
        from services.pomodoro_service import PomodoroTimer
        clock = FakeClock()
        kw.setdefault("auto_start", False)
        return PomodoroTimer(2, 1, 3, 2, clock=clock, **kw), clock

    def test_pause_resume_keeps_time_and_never_double_speeds(self):
        t, clock = self.make()
        t.start(); clock.advance(30)
        t.pause(); clock.advance(500)                 # time passing while paused must not count
        self.assertEqual(t.seconds_left, 90)
        t.resume(); t.resume(); t.start()             # repeated resumes are harmless
        clock.advance(30)
        self.assertEqual(t.seconds_left, 60)

    def test_reset_returns_to_full_phase_and_idle(self):
        t, clock = self.make()
        t.start(); clock.advance(50)
        t.reset()
        self.assertEqual((t.state, t.seconds_left), ("idle", 120))
        self.assertFalse(t.has_progress)

    def test_skip_does_not_credit_a_work_session(self):
        t, _ = self.make()
        event = t.skip()
        self.assertFalse(event.credited)
        self.assertEqual((t.completed_work, t.mode), (0, "Short Break"))

    def test_completion_credits_once_and_loads_break(self):
        t, clock = self.make()
        t.start(); clock.advance(121)
        event = t.tick()
        self.assertEqual((event.finished, event.next_mode, event.minutes, event.cycle_count), ("Work", "Short Break", 2, 1))
        self.assertIsNone(t.tick())                   # exactly once

    def test_long_break_cycle(self):
        t, clock = self.make()
        modes = []
        for _ in range(4):                            # interval is 2: work, short, work, LONG
            t.start(); clock.advance(200); event = t.tick()
            modes.append(event.next_mode)
            t.start(); clock.advance(200); t.tick()   # finish the break, back to work
        self.assertEqual(modes, ["Short Break", "Long Break", "Short Break", "Long Break"])

    def test_has_progress_only_when_started(self):
        t, clock = self.make()
        self.assertFalse(t.has_progress)
        t.start()
        self.assertFalse(t.has_progress)              # under one second in
        clock.advance(5)
        self.assertTrue(t.has_progress)
        t.pause()
        self.assertTrue(t.has_progress)

    def test_changing_settings_mid_phase_does_not_corrupt_the_running_phase(self):
        t, clock = self.make()
        t.start(); clock.advance(60)                   # half of a 2-minute phase
        t.apply_settings(10, 1, 3, 2)
        self.assertEqual(t.phase_seconds, 120)
        self.assertAlmostEqual(t.progress, 0.5, places=2)
        self.assertEqual(t.seconds_left, 60)
        clock.advance(61)
        t.tick()
        t.reset_all()
        self.assertEqual(t.seconds_left, 600)           # the new length applies to the next phase

    def test_settings_change_while_idle_applies_immediately(self):
        t, _ = self.make()
        t.apply_settings(30, 5, 15, 4)
        self.assertEqual(t.seconds_left, 1800)

    def test_overrun_reports_how_late_the_finish_was_noticed(self):
        t, clock = self.make()
        t.start(); clock.advance(120 + 90)             # the app was frozen for 90 s past the deadline
        event = t.tick()
        self.assertAlmostEqual(event.overrun, 90, places=3)

    def test_auto_start_after_overrun_is_not_charged_for_the_gap(self):
        t, clock = self.make(auto_start=True)
        t.start(); clock.advance(120 + 90)
        t.tick()
        self.assertTrue(t.running)
        self.assertEqual(t.seconds_left, 60)           # a full 1-minute break remains

    def test_unknown_mode_rejected(self):
        t, _ = self.make()
        with self.assertRaises(ValueError):
            t.set_mode("Nap")


# ----------------------------------------------------------------------------- presets

class PresetTests(DatabaseTestCase):

    def test_builtin_presets_listed_and_apply_updates_settings(self):
        from services import preset_service
        from services.settings_service import get_settings
        names = [p.name for p in preset_service.list_presets()]
        self.assertIn("Deep work", names)
        preset_service.apply_preset("Deep work")
        s = get_settings()
        self.assertEqual((s["work_minutes"], s["short_break"], s["long_break"], s["long_break_every"]), (50, 10, 30, 3))
        self.assertEqual(preset_service.matching_preset(), "Deep work")

    def test_custom_preset_roundtrip_update_and_delete(self):
        from services import preset_service
        preset_service.save_preset("Mine", 20, 4, 12, 3)
        preset_service.save_preset("Mine", 21, 4, 12, 3)            # same name updates
        found = preset_service.find_preset("Mine")
        self.assertEqual(found.work, 21)
        self.assertEqual(len([p for p in preset_service.list_presets() if p.name == "Mine"]), 1)
        preset_service.apply_preset("Mine")
        self.assertTrue(preset_service.delete_preset("Mine"))
        from services.settings_service import get_settings
        self.assertEqual(get_settings()["active_preset"], "")
        self.assertIsNone(preset_service.find_preset("Mine"))

    def test_invalid_presets_rejected(self):
        from services import preset_service
        for args in (("", 25, 5, 15, 4), ("x" * 31, 25, 5, 15, 4), ("Classic", 25, 5, 15, 4),
                     ("Bad", 0, 5, 15, 4), ("Bad", 25, "abc", 15, 4), ("Bad", 25, 5, 15, 99)):
            with self.assertRaises(ValueError, msg=str(args)):
                preset_service.save_preset(*args)

    def test_builtin_cannot_be_deleted_and_unknown_cannot_be_applied(self):
        from services import preset_service
        with self.assertRaises(ValueError):
            preset_service.delete_preset("Classic")
        with self.assertRaises(ValueError):
            preset_service.apply_preset("Nope")


# ----------------------------------------------------------------------------- tasks

class TaskFeatureTests(DatabaseTestCase):

    def test_create_edit_complete_delete(self):
        from services import task_service as T
        tid = T.add_task("Write", "Work", "High", "2026-12-20", notes="first draft")
        T.update_task(tid, "Write more", "Study", "Low", "tomorrow", notes="second")
        d = T.get_task_details(tid)
        self.assertEqual((d["title"], d["category"], d["priority"], d["notes"]), ("Write more", "Study", "Low", "second"))
        T.complete_task(tid)
        self.assertEqual(T.get_task_details(tid)["completed"], 1)
        T.reopen_task(tid)
        self.assertEqual(T.get_task_details(tid)["completed"], 0)
        T.delete_task(tid)
        self.assertIsNone(T.get_task_details(tid))

    def test_invalid_input(self):
        from services import task_service as T
        for args in (("", "Work", "Low", ""), ("x" * 121, "Work", "Low", ""), ("a", "Nope", "Low", ""),
                     ("a", "Work", "Nope", ""), ("a", "Work", "Low", "31/12/2026"), ("a", "Work", "Low", "2026-02-30")):
            with self.assertRaises(ValueError, msg=str(args)):
                T.add_task(*args)
        with self.assertRaises(ValueError):
            T.add_task("a", "Work", "Low", "", notes="n" * 2001)
        with self.assertRaises(ValueError):
            T.add_task("a", "Work", "Low", "", recurrence="weekly")       # nothing to repeat from
        with self.assertRaises(ValueError):
            T.add_task("a", "Work", "Low", "2026-12-20", recurrence="hourly")
        with self.assertRaises(ValueError):
            T.update_task(999, "a", "Work", "Low", "")

    def test_update_without_notes_keeps_notes_and_recurrence(self):
        from services import task_service as T
        tid = T.add_task("a", "Work", "Low", "2026-12-20", notes="keep me", recurrence="weekly")
        T.update_task(tid, "a2", "Work", "Low", "2026-12-21")
        d = T.get_task_details(tid)
        self.assertEqual((d["notes"], d["recurrence"]), ("keep me", "weekly"))

    def test_next_occurrence_rules(self):
        from services.task_service import next_occurrence as n
        self.assertEqual(n(date(2026, 1, 31), "monthly", date(2026, 1, 1)), date(2026, 2, 28))
        self.assertEqual(n(date(2026, 12, 15), "monthly", date(2026, 12, 1)), date(2027, 1, 15))
        self.assertEqual(n(date(2026, 12, 11), "weekdays", date(2026, 12, 11)), date(2026, 12, 14))   # Fri -> Mon
        self.assertEqual(n(date(2026, 12, 14), "weekly", date(2026, 12, 14)), date(2026, 12, 21))
        self.assertEqual(n(date(2026, 12, 10), "daily", date(2026, 12, 13)), date(2026, 12, 13))      # late: back to today
        self.assertEqual(n(date(2026, 12, 13), "daily", date(2026, 12, 13)), date(2026, 12, 14))
        with self.assertRaises(ValueError):
            n(date(2026, 12, 13), "yearly")

    def test_completing_a_repeating_task_spawns_exactly_one_next_task_with_fresh_checklist(self):
        from services import task_service as T
        tid = T.add_task("Weekly review", "Work", "Medium", "2026-12-14", notes="agenda", recurrence="weekly")
        sid = T.add_subtask(tid, "gather notes"); T.set_subtask_done(sid, True)
        new = T.complete_task(tid, today=date(2026, 12, 14))
        self.assertIsNotNone(new)
        self.assertIsNone(T.complete_task(tid, today=date(2026, 12, 14)))     # already done: no second copy
        self.assertEqual(len(T.get_tasks()), 2)
        spawned = T.get_task_details(new)
        self.assertEqual((spawned["due_date"], spawned["notes"], spawned["recurrence"]), ("2026-12-21", "agenda", "weekly"))
        self.assertEqual([(t, d) for _, t, d in spawned["subtasks"]], [("gather notes", 0)])

    def test_non_repeating_task_spawns_nothing(self):
        from services import task_service as T
        tid = T.add_task("once", "Work", "Low", "2026-12-14")
        self.assertIsNone(T.complete_task(tid))
        self.assertEqual(len(T.get_tasks()), 1)

    def test_subtasks_add_toggle_delete_counts_and_cascade(self):
        from services import task_service as T
        tid = T.add_task("Big", "Work", "Low", "")
        a, b = T.add_subtask(tid, "one"), T.add_subtask(tid, "two")
        T.set_subtask_done(a, True)
        self.assertEqual(T.subtask_counts()[tid], (1, 2))
        T.delete_subtask(b)
        self.assertEqual([t for _, t, _ in T.get_subtasks(tid)], ["one"])
        with self.assertRaises(ValueError):
            T.add_subtask(tid, "   ")
        with self.assertRaises(ValueError):
            T.add_subtask(12345, "orphan")
        T.delete_task(tid)
        self.assertEqual(T.get_subtasks(tid), [])

    def test_search_covers_title_notes_and_checklist_and_escapes_wildcards(self):
        from services import task_service as T
        a = T.add_task("Alpha", "Work", "Low", "", notes="contains pineapple")
        b = T.add_task("Beta", "Work", "Low", ""); T.add_subtask(b, "buy mangoes")
        T.add_task("100% done", "Work", "Low", "")
        names = lambda q: sorted(r[1] for r in T.get_tasks(q))
        self.assertEqual(names("pineapple"), ["Alpha"])
        self.assertEqual(names("mango"), ["Beta"])
        self.assertEqual(names("100%"), ["100% done"])
        self.assertEqual(names("%"), ["100% done"])           # a literal percent, not "match everything"
        self.assertEqual(names("_"), [])

    def test_sorting_and_overdue_filter(self):
        from services import task_service as T
        today = date(2026, 12, 14)
        T.add_task("b-low-late", "Work", "Low", "2026-12-01")
        T.add_task("a-urgent-soon", "Work", "Urgent", "2026-12-20")
        T.add_task("c-high-none", "Work", "High", "")
        titles = lambda **kw: [r[1] for r in T.get_tasks(today=today, **kw)]
        self.assertEqual(titles(sort="Priority"), ["a-urgent-soon", "c-high-none", "b-low-late"])
        self.assertEqual(titles(sort="Due date"), ["b-low-late", "a-urgent-soon", "c-high-none"])
        self.assertEqual(titles(sort="Title"), ["a-urgent-soon", "b-low-late", "c-high-none"])
        self.assertEqual(titles(sort="Newest"), ["c-high-none", "a-urgent-soon", "b-low-late"])
        self.assertEqual(titles(status="Overdue"), ["b-low-late"])
        self.assertEqual(titles(sort="nonsense"), titles(sort="Priority"))   # unknown sort falls back safely

    def test_get_tasks_row_shape_is_unchanged(self):
        from services import task_service as T
        T.add_task("x", "Work", "Low", "")
        self.assertEqual(len(T.get_tasks()[0]), 7)

    def test_recommend_next_explains_its_choice(self):
        from services import task_service as T
        today = date(2026, 12, 14)
        self.assertIsNone(T.recommend_next(today))
        T.add_task("someday urgent", "Work", "Urgent", "")
        T.add_task("due soon", "Work", "Low", "2026-12-16")
        self.assertEqual(T.recommend_next(today)["title"], "due soon")
        T.add_task("late", "Work", "Low", "2026-12-10")
        pick = T.recommend_next(today)
        self.assertEqual(pick["title"], "late")
        self.assertIn("Overdue by 4 days", pick["reason"])
        T.add_task("today", "Work", "Low", "2026-12-14")
        self.assertEqual(T.recommend_next(today)["title"], "late")       # overdue still wins over today

    def test_session_link_and_atomic_recording(self):
        from services import session_service as S, task_service as T
        tid = T.add_task("Focus on me", "Work", "Low", "")
        S.record_finished(25, "Work", tid, datetime(2026, 12, 14, 9, 0, 0))
        S.record_finished(5, "Short Break", tid, datetime(2026, 12, 14, 9, 30, 0))     # breaks never credit a task
        d = T.get_task_details(tid)
        self.assertEqual((d["pomodoros"], d["sessions"], d["focus_minutes"]), (1, 1, 25))
        self.assertEqual(T.get_task_sessions(tid), [("2026-12-14 09:00:00", 25)])

    def test_record_finished_rolls_back_if_task_update_fails(self):
        from services import db, session_service as S
        with db.connect() as conn:
            conn.execute("CREATE TRIGGER block BEFORE UPDATE ON tasks BEGIN SELECT RAISE(ABORT, 'nope'); END")
            conn.execute("INSERT INTO tasks (title) VALUES ('t')")
        with self.assertRaises(sqlite3.Error):
            S.record_finished(25, "Work", 1)
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)


# ----------------------------------------------------------------------------- migrations

class MigrationTests(DatabaseTestCase):

    def _legacy_20_database(self):
        """A FocusFlow 2.0.0 file: current columns, but never stamped with a schema version."""
        import config
        config.DB_PATH.unlink()
        conn = sqlite3.connect(config.DB_PATH)
        conn.executescript("""
            CREATE TABLE tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT, priority TEXT,
                due_date TEXT, completed INTEGER DEFAULT 0, pomodoros INTEGER DEFAULT 0, created_at TEXT, completed_at TEXT);
            CREATE TABLE sessions(id INTEGER PRIMARY KEY AUTOINCREMENT, completed_at TEXT, minutes INTEGER,
                session_type TEXT DEFAULT 'Work', task_id INTEGER);
            CREATE TABLE settings(id INTEGER PRIMARY KEY, work_minutes INTEGER, short_break INTEGER, long_break INTEGER,
                long_break_every INTEGER, notifications INTEGER DEFAULT 1, sounds INTEGER DEFAULT 1, theme TEXT DEFAULT 'Dark',
                auto_start INTEGER DEFAULT 1, daily_goal INTEGER DEFAULT 4, animations INTEGER DEFAULT 1, cursor_fx INTEGER DEFAULT 1);
            INSERT INTO settings VALUES (1, 50, 10, 30, 3, 0, 0, 'Light', 0, 6, 0, 0);
            INSERT INTO tasks (title, category, priority, due_date, completed, pomodoros) VALUES ('keep me', 'Work', 'High', '2026-12-20', 0, 3);
            INSERT INTO sessions (completed_at, minutes, session_type, task_id) VALUES ('2026-12-01 10:00:00', 50, 'Work', 1);
        """)
        conn.commit(); conn.close()

    def test_20_database_upgrades_in_place_without_losing_anything(self):
        import config
        from services import backup_service, db
        from services.settings_service import get_settings
        self._legacy_20_database()
        db.init_db()
        s = get_settings()
        self.assertEqual((s["work_minutes"], s["theme"], s["daily_goal"], s["notifications"], s["animations"]), (50, "Light", 6, 0, 0))
        self.assertEqual((s["weekly_goal"], s["motion"], s["sound_choice"], s["auto_backup"]), (20, "Full", "Chime", 1))
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT title, pomodoros, notes, recurrence FROM tasks").fetchone(), ("keep me", 3, "", ""))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
        snapshots = [b for b in backup_service.list_backups() if b.kind == "pre-migration-v0"]
        self.assertEqual(len(snapshots), 1)                          # the upgrade made its own safety copy
        self.assertEqual(backup_service.validate_database(snapshots[0].path).tasks, 1)

    def test_current_database_is_not_snapshotted_again(self):
        from services import backup_service, db
        db.init_db(); db.init_db()
        self.assertEqual([b for b in backup_service.list_backups() if "migration" in b.kind], [])

    def test_newer_database_is_refused_and_left_untouched(self):
        import config
        from services import db
        with db.connect() as conn:
            conn.execute("PRAGMA user_version=99")
        before = config.DB_PATH.read_bytes()
        with self.assertRaises(db.DatabaseTooNewError):
            db.init_db()
        self.assertEqual(config.DB_PATH.read_bytes(), before)

    def test_foreign_keys_are_enforced_for_checklist_items(self):
        from services import db
        with self.assertRaises(sqlite3.IntegrityError):
            with db.connect() as conn:
                conn.execute("INSERT INTO subtasks (task_id, title) VALUES (999, 'orphan')")


# ----------------------------------------------------------------------------- backup & restore

class BackupTests(DatabaseTestCase):

    def seed(self):
        from services import session_service as S, task_service as T
        tid = T.add_task("Report", "Work", "High", "2026-12-20", notes="n", recurrence="weekly")
        T.add_subtask(tid, "step")
        S.record_finished(25, "Work", tid, datetime(2026, 12, 1, 10, 0, 0))
        return tid

    def test_backup_is_verified_and_listed(self):
        from services import backup_service as B
        self.seed()
        path = B.create_backup("manual")
        result = B.validate_database(path)
        self.assertTrue(result.ok)
        self.assertEqual((result.tasks, result.sessions), (1, 1))
        self.assertEqual([b.kind for b in B.list_backups()], ["manual"])

    def test_backup_to_explicit_path_refuses_to_overwrite(self):
        import config
        from services import backup_service as B
        target = config.DB_PATH.parent / "mine.db"
        B.create_backup(destination=target)
        with self.assertRaises(B.BackupError):
            B.create_backup(destination=target)

    def test_validation_rejects_bad_files_with_clear_messages(self):
        import config
        from services import backup_service as B
        folder = config.DB_PATH.parent
        self.assertIn("doesn't exist", B.validate_database(folder / "nope.db").error)
        (folder / "empty.db").write_bytes(b"")
        self.assertIn("empty", B.validate_database(folder / "empty.db").error)
        (folder / "junk.db").write_bytes(b"this is not sqlite" * 100)
        self.assertFalse(B.validate_database(folder / "junk.db").ok)
        other = sqlite3.connect(folder / "other.db"); other.execute("CREATE TABLE x(a)"); other.commit(); other.close()
        self.assertIn("doesn't look like a FocusFlow database", B.validate_database(folder / "other.db").error)
        partial = sqlite3.connect(folder / "partial.db")
        partial.execute("CREATE TABLE tasks(id, title)"); partial.execute("CREATE TABLE sessions(id)"); partial.execute("CREATE TABLE settings(id)")
        partial.commit(); partial.close()
        self.assertIn("missing", B.validate_database(folder / "partial.db").error)
        newer = sqlite3.connect(folder / "newer.db")
        newer.executescript("CREATE TABLE tasks(id,title,category,priority,due_date,completed);"
                            "CREATE TABLE sessions(id,completed_at,minutes);"
                            "CREATE TABLE settings(id,work_minutes,short_break,long_break,long_break_every);"
                            "PRAGMA user_version=99;")
        newer.close()
        self.assertIn("newer version", B.validate_database(folder / "newer.db").error)

    def test_restore_replaces_data_and_saves_a_safety_copy_first(self):
        from services import backup_service as B, task_service as T
        self.seed()
        backup = B.create_backup("manual")
        T.add_task("added after backup", "Work", "Low", "")
        result = B.restore_backup(backup)
        self.assertEqual([t[1] for t in T.get_tasks()], ["Report"])
        self.assertIsNotNone(result.safety_backup)
        safety = B.validate_database(result.safety_backup)
        self.assertEqual(safety.tasks, 2)                          # the "after backup" task is recoverable
        self.assertEqual(T.get_task_details(1)["notes"], "n")

    def test_restore_of_corrupt_file_changes_nothing(self):
        import config
        from services import backup_service as B
        self.seed()
        bad = config.DB_PATH.parent / "bad.db"
        bad.write_bytes(b"garbage" * 200)
        before = config.DB_PATH.read_bytes()
        with self.assertRaises(B.BackupError):
            B.restore_backup(bad)
        self.assertEqual(config.DB_PATH.read_bytes(), before)
        self.assertEqual([b for b in B.list_backups() if b.kind == "before-restore"], [])

    def test_restore_failure_during_swap_leaves_original_and_no_staging_file(self):
        import config
        from services import backup_service as B, task_service as T
        self.seed()
        backup = B.create_backup("manual")
        T.add_task("current", "Work", "Low", "")
        with mock.patch("services.backup_service.os.replace", side_effect=PermissionError(13, "locked")):
            with self.assertRaises(B.BackupError) as ctx:
                B.restore_backup(backup)
        self.assertIn("unchanged", str(ctx.exception))
        self.assertEqual(sorted(t[1] for t in T.get_tasks()), ["Report", "current"])
        self.assertFalse(list(config.DB_PATH.parent.glob("*.restoring")))

    def test_restore_aborts_when_safety_copy_cannot_be_made(self):
        from services import backup_service as B, task_service as T
        self.seed()
        backup = B.create_backup("manual")
        T.add_task("current", "Work", "Low", "")
        real = B.create_backup
        def failing(kind="manual", destination=None):
            if kind == "before-restore":
                raise B.BackupError("disk full")
            return real(kind, destination)
        with mock.patch("services.backup_service.create_backup", side_effect=failing):
            with self.assertRaises(B.BackupError) as ctx:
                B.restore_backup(backup)
        self.assertIn("Restore cancelled", str(ctx.exception))
        self.assertEqual(len(T.get_tasks()), 2)

    def test_cannot_restore_the_live_database_onto_itself(self):
        import config
        from services import backup_service as B
        self.seed()
        with self.assertRaises(B.BackupError):
            B.restore_backup(config.DB_PATH)

    def test_restore_upgrades_an_older_backup(self):
        import config
        from services import backup_service as B, db
        old = config.DB_PATH.parent / "v1.db"
        c = sqlite3.connect(old)
        c.executescript("""CREATE TABLE tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT, priority TEXT, due_date TEXT, completed INTEGER DEFAULT 0);
            CREATE TABLE sessions(id INTEGER PRIMARY KEY AUTOINCREMENT, completed_at TEXT, minutes INTEGER);
            CREATE TABLE settings(id INTEGER PRIMARY KEY, work_minutes INTEGER, short_break INTEGER, long_break INTEGER, long_break_every INTEGER);
            INSERT INTO settings VALUES (1,30,6,20,3);
            INSERT INTO tasks(title,category,priority,due_date) VALUES ('legacy','Work','High','');
            INSERT INTO sessions(completed_at,minutes) VALUES ('2026-07-24 10:37:07',25);""")
        c.close()
        result = B.restore_backup(old)
        self.assertEqual((result.tasks, result.sessions), (1, 1))
        from services.settings_service import get_settings
        self.assertEqual(get_settings()["work_minutes"], 30)
        with db.connect() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
            self.assertEqual(conn.execute("SELECT session_type FROM sessions").fetchone()[0], "Work")

    def test_auto_backup_runs_when_due_prunes_only_autos_and_respects_setting(self):
        from services import backup_service as B
        from services.settings_service import update_settings
        self.assertIsNone(B.auto_backup_if_due())                  # empty database: nothing worth saving
        self.seed()
        manual = B.create_backup("manual")
        first = B.auto_backup_if_due()
        self.assertIsNotNone(first)
        self.assertIsNone(B.auto_backup_if_due())                  # one per day
        later = datetime.now() + timedelta(hours=25)
        for _ in range(9):
            B.auto_backup_if_due(keep=3, now=later)
            later += timedelta(hours=25)
            # make the previous auto look old so the next call is due
            for b in B.list_backups():
                os.utime(b.path, (later.timestamp() - 90000,) * 2)
        kinds = [b.kind for b in B.list_backups()]
        self.assertLessEqual(kinds.count("auto"), 3)
        self.assertTrue(manual.exists())                            # manual backups are never pruned
        update_settings(auto_backup=0)
        for b in B.list_backups():
            os.utime(b.path, (0, 0))
        self.assertIsNone(B.auto_backup_if_due())

    def test_reset_makes_a_backup_first_and_aborts_if_it_cannot(self):
        from services import backup_service as B, data_service, task_service as T
        self.seed()
        saved = data_service.reset_all_data()
        self.assertEqual(T.get_tasks(), [])
        self.assertEqual(B.validate_database(saved).tasks, 1)
        B.restore_backup(saved)
        self.assertEqual(len(T.get_tasks()), 1)
        with mock.patch("services.data_service.create_backup", side_effect=B.BackupError("disk full")):
            with self.assertRaises(B.BackupError) as ctx:
                data_service.reset_all_data()
        self.assertIn("Nothing was deleted", str(ctx.exception))
        self.assertEqual(len(T.get_tasks()), 1)

    # ---- JSON export / import

    def test_json_roundtrip_into_an_empty_database(self):
        import config
        from services import backup_service as B, data_service, task_service as T
        self.seed()
        out = config.DB_PATH.parent / "export.json"
        counts = B.export_json(out)
        self.assertEqual(counts, {"tasks": 1, "subtasks": 1, "sessions": 1, "presets": 0})
        data_service.reset_all_data(backup=False)
        T.add_task("placeholder", "Work", "Low", "")                 # so the imported task gets a different id
        result = B.import_json(out)
        self.assertEqual((result.tasks, result.subtasks, result.sessions), (1, 1, 1))
        imported = [t for t in T.get_tasks() if t[1] == "Report"][0][0]
        self.assertNotEqual(imported, 1)
        d = T.get_task_details(imported)
        self.assertEqual((d["title"], d["notes"], d["recurrence"]), ("Report", "n", "weekly"))
        self.assertEqual((d["sessions"], len(d["subtasks"])), (1, 1))     # session and checklist followed the new id

    def test_importing_the_same_file_twice_adds_nothing(self):
        import config
        from services import backup_service as B, task_service as T
        self.seed()
        out = config.DB_PATH.parent / "export.json"
        B.export_json(out)
        result = B.import_json(out)
        self.assertEqual((result.tasks, result.subtasks, result.sessions), (0, 0, 0))
        self.assertGreater(result.skipped, 0)
        self.assertEqual(len(T.get_tasks()), 1)

    def test_import_never_changes_or_deletes_existing_rows(self):
        import config
        from services import backup_service as B, task_service as T
        out = config.DB_PATH.parent / "e.json"
        self.seed(); B.export_json(out)
        T.update_task(1, "Report (edited)", "Work", "High", "2026-12-20")
        T.add_task("extra", "Work", "Low", "")
        B.import_json(out)
        titles = sorted(t[1] for t in T.get_tasks())
        self.assertIn("Report (edited)", titles)
        self.assertIn("extra", titles)
        self.assertIn("Report", titles)                            # the original differs, so it is added, not merged over

    def test_invalid_imports_are_rejected_without_touching_data(self):
        import config
        from services import backup_service as B, task_service as T
        self.seed()
        folder = config.DB_PATH.parent
        def write(name, payload):
            path = folder / name
            path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
            return path
        good = {"format": "focusflow-export", "format_version": 1, "tasks": [], "sessions": [], "subtasks": [], "presets": []}
        cases = {
            "notjson.json": "{ nope",
            "wrongformat.json": {"format": "other"},
            "newer.json": {**good, "format_version": 9},
            "badsection.json": {**good, "tasks": "x"},
            "badtask.json": {**good, "tasks": [{"id": 1, "title": ""}]},
            "baddate.json": {**good, "tasks": [{"id": 1, "title": "t", "due_date": "tomorrow"}]},
            "badsession.json": {**good, "sessions": [{"completed_at": "yesterday", "minutes": 5}]},
            "badminutes.json": {**good, "sessions": [{"completed_at": "2026-12-01 10:00:00", "minutes": -5}]},
            "badtype.json": {**good, "tasks": [{"id": 1, "title": 5}]},
        }
        for name, payload in cases.items():
            with self.assertRaises(B.BackupError, msg=name):
                B.import_json(write(name, payload))
        self.assertEqual(len(T.get_tasks()), 1)

    def test_import_is_all_or_nothing_when_a_write_fails_midway(self):
        import config
        from services import backup_service as B, db, task_service as T
        out = config.DB_PATH.parent / "e.json"
        payload = {"format": "focusflow-export", "format_version": 1,
                   "tasks": [{"id": 1, "title": "from file", "category": "Work", "priority": "Low", "due_date": "", "completed": 0}],
                   "sessions": [{"completed_at": "2026-12-01 10:00:00", "minutes": 25, "session_type": "Work"}],
                   "subtasks": [], "presets": []}
        out.write_text(json.dumps(payload), encoding="utf-8")
        with db.connect() as conn:
            conn.execute("CREATE TRIGGER stop BEFORE INSERT ON sessions BEGIN SELECT RAISE(ABORT, 'disk error'); END")
        with self.assertRaises(B.BackupError):
            B.import_json(out)
        self.assertEqual(T.get_tasks(), [])                        # the task inserted before the failure was rolled back

    def test_imported_presets_cannot_shadow_builtins(self):
        import config
        from services import backup_service as B, preset_service
        out = config.DB_PATH.parent / "p.json"
        out.write_text(json.dumps({"format": "focusflow-export", "format_version": 1, "tasks": [], "sessions": [], "subtasks": [],
                                   "presets": [{"name": "Classic", "work_minutes": 1, "short_break": 1, "long_break": 1, "long_break_every": 1},
                                               {"name": "Mine", "work_minutes": 20, "short_break": 4, "long_break": 12, "long_break_every": 3}]}))
        result = B.import_json(out)
        self.assertEqual(result.presets, 1)
        self.assertEqual(preset_service.find_preset("Classic").work, 25)


# ----------------------------------------------------------------------------- statistics

class AnalyticsTests(DatabaseTestCase):
    TODAY = date(2026, 12, 14)                                     # a Monday

    def session(self, day, minutes=25, hour=10, kind="Work", task=None):
        from services import session_service as S
        S.save_session(minutes, kind, task, datetime(day.year, day.month, day.day, hour, 0, 0))

    def test_compare_periods(self):
        from services import analytics_service as A
        for d in range(0, 7):
            self.session(self.TODAY - timedelta(days=d), 30)       # this week: 7 x 30 = 210
        for d in range(7, 10):
            self.session(self.TODAY - timedelta(days=d), 10)       # the week before: 3 x 10 = 30
        info = A.compare_periods(7, self.TODAY)
        self.assertEqual((info["current"]["minutes"], info["previous"]["minutes"]), (210, 30))
        self.assertEqual(info["minutes_change_pct"], 600)
        self.assertIsNone(A.compare_periods(7, self.TODAY - timedelta(days=60))["minutes_change_pct"])   # no baseline: no percentage

    def test_breaks_never_count_as_focus(self):
        from services import analytics_service as A
        self.session(self.TODAY, 5, kind="Short Break")
        self.assertEqual(A.compare_periods(7, self.TODAY)["current"]["minutes"], 0)

    def test_focus_by_category_includes_no_task_bucket(self):
        from services import analytics_service as A, task_service as T
        study = T.add_task("s", "Study", "Low", ""); work = T.add_task("w", "Work", "Low", "")
        self.session(self.TODAY, 25, task=study); self.session(self.TODAY, 50, task=work); self.session(self.TODAY, 10)
        self.assertEqual(A.focus_by_category(), [("Work", 50), ("Study", 25), ("No task", 10)])
        self.assertEqual(A.focus_by_category("2026-12-15"), [])

    def test_weekly_trend_is_continuous_and_ordered(self):
        from services import analytics_service as A
        self.session(self.TODAY, 25); self.session(self.TODAY - timedelta(days=14), 40)
        trend = A.weekly_trend(4, self.TODAY)
        self.assertEqual([w["week_start"] for w in trend], ["2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14"])
        self.assertEqual([w["minutes"] for w in trend], [0, 40, 0, 25])

    def test_patterns_are_withheld_until_there_is_enough_data(self):
        from services import analytics_service as A
        for d in range(2):
            self.session(self.TODAY - timedelta(days=d), 25, hour=22)
        self.assertIsNone(A.hour_profile()["best_hour"])
        self.assertIsNone(A.weekday_profile()["best_day"])
        for d in range(2, 10):
            self.session(self.TODAY - timedelta(days=d), 25, hour=9)
        profile = A.hour_profile()
        self.assertTrue(profile["reliable"])
        self.assertEqual(profile["best_hour"], 9)
        self.assertIsNotNone(A.weekday_profile()["best_day"])

    def test_goal_progress_uses_settings_and_monday_week(self):
        from services import analytics_service as A
        from services.settings_service import update_settings
        update_settings(daily_goal=3, weekly_goal=10)
        self.session(self.TODAY); self.session(self.TODAY - timedelta(days=1))         # Sunday: previous week
        goals = A.goal_progress(self.TODAY)
        self.assertEqual((goals["daily"], goals["weekly"], goals["week_start"]), ((1, 3), (1, 10), "2026-12-14"))

    def test_recent_activity_mixes_sessions_and_tasks_newest_first(self):
        from services import analytics_service as A, task_service as T
        tid = T.add_task("Essay", "Study", "Low", "")
        self.session(date(2026, 12, 1), 25, task=tid)
        T.complete_task(tid)
        events = A.recent_activity(5)
        self.assertEqual([e["kind"] for e in events], ["task", "session"])
        self.assertIn("Essay", events[1]["text"])

    def test_insights_cite_their_numbers_and_never_mention_ai(self):
        from services.insight_service import get_insights
        from services import task_service as T
        T.add_task("old", "Work", "Low", "2020-01-01")
        for d in range(10):
            self.session(self.TODAY - timedelta(days=d), 25, hour=9)
        info = get_insights(self.TODAY)
        self.assertEqual(info["tips"], [d["tip"] for d in info["details"]])
        self.assertTrue(all(d["why"] for d in info["details"]))
        self.assertTrue(any("overdue" in t.lower() for t in info["tips"]))
        self.assertIn("09:00", " ".join(label_value for _, _, label_value in info["metrics"]))
        text = json.dumps(info).lower()
        self.assertNotIn(" ai ", text)
        self.assertIn("rules", info["method"])

    def test_insights_with_no_data(self):
        from services.insight_service import get_insights
        info = get_insights(self.TODAY)
        self.assertEqual(len(info["tips"]), 1)
        self.assertIn("No focus sessions", info["details"][0]["why"])

    def test_dashboard_overview(self):
        from services.dashboard_service import get_dashboard_overview
        from services import task_service as T
        T.add_task("due", "Work", "High", "2026-12-14")
        self.session(self.TODAY)
        o = get_dashboard_overview(self.TODAY)
        self.assertEqual(o["next_task"]["title"], "due")
        self.assertEqual(o["goals"]["daily"][0], 1)
        self.assertTrue(o["recent"])

    def test_summary_markdown_states_only_stored_figures(self):
        from services.export_service import build_summary
        self.session(self.TODAY, 25)
        text = build_summary("Week", self.TODAY)
        self.assertIn("Focus sessions: 1", text)
        self.assertIn("Focus time: 25 min", text)
        self.assertIn("nothing is estimated", text)


# ----------------------------------------------------------------------------- settings

class SettingsFeatureTests(DatabaseTestCase):

    def test_new_settings_persist_and_defaults(self):
        from services.settings_service import get_settings, update_settings
        s = get_settings()
        self.assertEqual((s["weekly_goal"], s["motivation"], s["sound_choice"], s["motion"], s["notify_focus"], s["auto_backup"]),
                         (20, 0, "Chime", "Full", 1, 1))
        update_settings(weekly_goal=12, motivation=1, sound_choice="Bell", notify_break=0, motion="Reduced")
        from services import db
        db.init_db()
        s = get_settings()
        self.assertEqual((s["weekly_goal"], s["motivation"], s["sound_choice"], s["notify_break"], s["motion"]), (12, 1, "Bell", 0, "Reduced"))
        self.assertEqual(s["animations"], 1)

    def test_motion_and_animations_stay_in_sync(self):
        from services.settings_service import get_settings, update_settings
        update_settings(motion="Off")
        self.assertEqual(get_settings()["animations"], 0)
        update_settings(animations=1)
        self.assertEqual((get_settings()["animations"], get_settings()["motion"]), (1, "Full"))
        update_settings(motion="Reduced")
        update_settings(animations=0)
        self.assertEqual(get_settings()["motion"], "Off")

    def test_invalid_values_rejected_and_nothing_saved(self):
        from services.settings_service import get_settings, update_settings
        for change in ({"weekly_goal": 0}, {"weekly_goal": 500}, {"weekly_goal": "x"}, {"sound_choice": "Gong"},
                       {"motion": "Wild"}, {"theme": "Neon"}):
            with self.assertRaises(ValueError, msg=str(change)):
                update_settings(**change)
        with self.assertRaises(ValueError):
            update_settings(work_minutes=25, weekly_goal=0)       # one bad value rejects the whole change
        self.assertEqual(get_settings()["weekly_goal"], 20)
        with self.assertRaises(KeyError):
            update_settings(nonsense=1)

    def test_notification_kinds_respect_their_switches(self):
        from services import notification_service as N
        from services.settings_service import update_settings
        fake_plyer = mock.MagicMock()
        with mock.patch.dict("sys.modules", {"plyer": fake_plyer}), mock.patch("threading.Thread") as thread:
            update_settings(notify_break=0)
            self.assertTrue(N.notify("t", "m", kind="focus"))
            self.assertFalse(N.notify("t", "m", kind="break"))
            update_settings(notifications=0)
            self.assertFalse(N.notify("t", "m", kind="focus"))
            self.assertTrue(N.notify("t", "m", force=True))

    def test_messages_use_real_numbers_and_motivation_is_optional(self):
        from services.message_service import finished_message as m
        self.assertIn("2 of 4", m("Work", 2, 4))
        self.assertIn("daily goal", m("Work", 4, 4))
        self.assertIn("past your goal", m("Work", 6, 4))
        self.assertEqual(m("Short Break", 0, 0), "Break over. Ready to focus?")
        self.assertGreater(len(m("Work", 2, 4, motivation=True)), len(m("Work", 2, 4)))
        self.assertEqual(m("Work", 2, 4, motivation=True), m("Work", 2, 4, motivation=True))     # deterministic


# ----------------------------------------------------------------------------- exports & history

class ExportAndHistoryTests(DatabaseTestCase):

    def read(self, path):
        with open(path, newline="", encoding="utf-8-sig") as handle:
            return list(csv.reader(handle))

    def test_sessions_csv_has_task_columns_and_filters(self):
        import config
        from services import export_service as E, session_service as S, task_service as T
        tid = T.add_task("Essay", "Study", "Low", "")
        S.save_session(25, "Work", tid, datetime(2026, 12, 1, 9, 30, 0))
        S.save_session(5, "Short Break", None, datetime(2026, 12, 2, 9, 30, 0))
        path = str(config.DB_PATH.parent / "s.csv")
        self.assertEqual(E.export_sessions_csv(path), 2)
        rows = self.read(path)
        self.assertEqual(rows[0], ["Date", "Time", "Minutes", "Type", "Task", "Category"])
        self.assertEqual(rows[1], ["2026-12-01", "09:30:00", "25", "Work", "Essay", "Study"])
        self.assertEqual(E.export_sessions_csv(path, date_from="2026-12-02"), 1)
        self.assertEqual(E.export_sessions_csv(path, date_from="2026-12-05"), 0)
        with self.assertRaises(ValueError):
            E.export_sessions_csv(path, date_from="12/02/2026")

    def test_csv_cells_cannot_run_as_spreadsheet_formulas(self):
        import config
        from services import export_service as E, task_service as T
        T.add_task("=HYPERLINK(\"http://evil\")", "Work", "Low", "", notes="@SUM(A1)")
        T.add_task("-2+3", "Work", "Low", "")
        path = str(config.DB_PATH.parent / "t.csv")
        E.export_tasks_csv(path)
        flat = [cell for row in self.read(path)[1:] for cell in row]
        self.assertFalse(any(c.startswith(("=", "+", "@")) for c in flat))
        self.assertIn("'=HYPERLINK(\"http://evil\")", flat)
        self.assertIn("'-2+3", flat)

    def test_task_csv_includes_notes_repeat_and_checklist_progress(self):
        import config
        from services import export_service as E, task_service as T
        tid = T.add_task("Plan", "Work", "High", "2026-12-20", notes="remember", recurrence="weekly")
        sid = T.add_subtask(tid, "a"); T.add_subtask(tid, "b"); T.set_subtask_done(sid, True)
        path = str(config.DB_PATH.parent / "t.csv")
        E.export_tasks_csv(path)
        header, row = self.read(path)
        record = dict(zip(header, row))
        self.assertEqual((record["Repeats"], record["Checklist"], record["Notes"]), ("weekly", "1/2", "remember"))

    def test_failed_export_leaves_no_partial_file(self):
        import config
        from services import export_service as E
        target = config.DB_PATH.parent / "x.csv"
        with mock.patch("services.export_service.os.replace", side_effect=OSError(28, "No space left")):
            with self.assertRaises(OSError):
                E.export_tasks_csv(str(target))
        self.assertFalse(target.exists())
        self.assertFalse(Path(str(target) + ".tmp").exists())

    def test_history_date_range_task_filter_and_validation(self):
        from services import session_service as S, task_service as T
        from services.history_service import get_history, get_history_details
        a = T.add_task("A", "Work", "Low", ""); b = T.add_task("B", "Study", "Low", "")
        S.save_session(25, "Work", a, datetime(2026, 12, 1, 9, 0, 0))
        S.save_session(25, "Work", b, datetime(2026, 12, 5, 9, 0, 0))
        S.save_session(5, "Short Break", None, datetime(2026, 12, 5, 9, 30, 0))
        self.assertEqual(len(get_history()), 3)
        self.assertEqual(len(get_history(date_from="2026-12-02", date_to="2026-12-05")), 2)
        self.assertEqual([r[3] for r in get_history(task_id=a)], ["A"])
        self.assertEqual(len(get_history(date_to="2026-12-01")), 1)
        self.assertEqual([r[3] for r in get_history(search="Study")], ["B"])             # category is searchable
        self.assertEqual(get_history_details(session_type="Breaks")[0]["type"], "Short Break")
        self.assertEqual(get_history()[0][0], "2026-12-05 09:30:00")                      # newest first by time
        with self.assertRaises(ValueError):
            get_history(date_from="2026-12-05", date_to="2026-12-01")
        with self.assertRaises(ValueError):
            get_history(date_from="soon")


if __name__ == "__main__":
    unittest.main()
