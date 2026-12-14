# Changelog

## 2.1.0

Reliability, data safety and a more useful task and statistics experience. Existing 1.x and 2.0 databases are upgraded in place; a copy is saved to the `backups` folder first.

### Added
- **Backup and recovery:** manual backup, validated restore (integrity check, schema check, refuses newer-version files, saves a safety copy first, swaps in atomically), JSON export / additive import, automatic rolling daily backup, backup before reset and before schema upgrades.
- **Timer presets** (Classic, Short sprints, Deep work, Ultradian + custom) and a **weekly goal**.
- **Tasks:** notes, checklist items, repeating tasks (daily / weekdays / weekly / monthly), sort options, an *Overdue* filter, search across notes and checklist items, and a *suggested next task* with its reason.
- **Statistics and dashboard:** period comparison, weekly goal, recent activity, focus time by category, 8-week trend, insights that list the numbers behind each tip, patterns (best hour / weekday) only after enough data, and a Markdown summary export.
- **History:** date-range filter, filtered CSV export. **Calendar:** complete / reopen tasks from the day panel.
- **Settings:** sound choice, notification kinds (focus end / break end), optional encouraging messages, motion level (Full / Reduced / Off), automatic-backup switch.
- Schema versioning (`PRAGMA user_version`), foreign keys enabled, new indexes.

### Changed
- Sessions are recorded with the time they actually ended, even if the window was unresponsive, and the session and its task credit are written in one transaction. A failed save is kept and retried instead of lost.
- A running phase keeps its length when durations are changed in Settings (previously the ring and countdown could disagree); new lengths apply from the next phase.
- Reset, skip, switching phase and closing the window ask first when a focus session in progress would be discarded.
- The tick loop can no longer be stopped by a single error, and is cancelled when the page is destroyed.
- Session CSV now includes task and category; task CSV includes notes, repeat rule and checklist progress. Cells beginning with `=`, `+`, `-` or `@` are prefixed so spreadsheets do not run them as formulas. Exports are written to a temporary file first, so a failure leaves no partial file.
- Reset data now makes a backup first and is cancelled if the backup fails.
- History is ordered by completion time. Search also matches task title and category.
- An unreadable or too-new database now shows a message instead of a traceback.

### Fixed
- **Calendar crashed** when stepping back from January (month arithmetic only handled landing on month 0 or 13). This was the one failing test in the previous "62 passing".
- The "Focus time by category" donut would have been labelled in tasks instead of minutes (caught in a real screenshot, with a regression test).
- The cursor ring could flicker while another window covered the pointer, because the covered state was forgotten between polls. A cursor-overlay test depended on the fake clock's starting value, which this exposed.
- A test that read settings without a temporary database could migrate or modify the project's real `focusflow.db`; the tests are now isolated process-wide.

### Housekeeping
- Added a `.gitignore` (Python caches, `database/backups/`, local databases). Removed the empty, unused `ui/timer_page.py`.
- Not touched, but worth a look: the repository still tracks `database/focusflow.db` (a real database with one session and `long_break_every = 30`) and a stray `package-lock.json`. Consider `git rm --cached database/focusflow.db`.

## 2.0.0

A ground-up refresh of the interface and a rewrite of the core, with the same data and the same idea.

### Added
- Dock navigation (spring magnification, hop on click, badges, tooltips, right-click menus), ported from React Bits' `Dock`.
- `RotatingText` (slide / flip / blur / scale / drop, stagger, highlight block), ported from React Bits, used for page titles and the dashboard headline.
- Cursor animation on Windows: trail, magnetic ring, click ripples. Verified click-through; disabled automatically if it can't be confirmed.
- Timer ring with phase colours, glow, confetti, live window-title countdown, session dots, task selector and keyboard shortcuts.
- Native animated bar / donut charts and a 12-week activity heatmap (Matplotlib removed).
- Native month calendar with priority dots and click-to-add (`tkcalendar` removed).
- `Ctrl + K` command palette; `Ctrl + 1…8` and `Ctrl + N` shortcuts.
- Light theme, "System" theme, persistent settings, "Animations" and "Cursor effects" switches, daily goal, auto-start toggle.
- Task improvements: quick due dates, reopen completed tasks, status / category / priority filters, session counts.
- Achievements with progress bars; best-streak tracking.
- Break sessions are now logged and shown in History; sessions link to the selected task.
- Export tasks as CSV; open data folder; reset data.
- Test suite (62 tests), headless UI harness, `tools/render_previews.py`, `CHANGELOG.md`.

### Changed
- One database layer (`services/db.py`) with in-place migrations for v1 databases.
- Database path no longer depends on the working directory; packaged builds use `%APPDATA%/FocusFlow`.
- Insights are described honestly as local rules (no AI service).
- Dashboard "focus minutes" is the real sum of finished work minutes (was `pomodoros × 25`).

### Fixed
- **Timer ran at double speed after pause/resume** (a second countdown loop was started each time). Replaced by a monotonic-clock state machine.
- Timer ignored changed durations until reset; the sound and notification switches were saved but never consulted.
- Statistics filter (Today / Week / Month) had no effect; the export button was re-created on every refresh.
- Priority sorting was alphabetical (Medium > Low > High); now Urgent → Low.
- "Today" / "This Week" history filters used UTC while sessions are stored in local time.
- An invalid due date crashed the calendar later; dates are now validated on entry.
- App crashed at start on macOS/Linux (`winsound`) or without `plyer`; both are now optional.
- `winsound.Beep` froze the window for half a second; sounds now play on a worker thread.
- Weekly chart skipped days without sessions; empty days now appear as zero.
- Several modules created a `sessions` table with conflicting schemas.
- Calendar did not refresh after task changes.
- Nested same-quote f-strings required Python 3.12+; the code now runs on 3.10+.

### Removed
- Sidebar, `stat_card`, `productivity_chart`, empty `timer_page` (replaced by the dock and new widgets).
- Dependencies: `matplotlib`, `tkcalendar`.
