# 🍅 FocusFlow

![Version](https://img.shields.io/badge/version-2.1.0-ff5a43)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python)
![CustomTkinter](https://img.shields.io/badge/GUI-CustomTkinter-green)
![SQLite](https://img.shields.io/badge/Database-SQLite-blue)
![Tests](https://img.shields.io/badge/tests-164%20passing-brightgreen)
![License](https://img.shields.io/badge/License-MIT-green)

A **Python Pomodoro productivity app** for students and professionals: focus timer, task manager, calendar, statistics and history in one fast, animated desktop application. Everything is stored locally in SQLite. There are no accounts and nothing leaves your machine.

---

# 🖥️ Preview

Screenshots of the running 2.1 app (real CustomTkinter on a virtual display, dark theme, filled with **demo data** so the charts have something to show; your numbers will differ):

<p align="center">
  <img src="docs/previews/app-dashboard.png" width="760" alt="Dashboard"><br>
  <img src="docs/previews/app-timer.png" width="760" alt="Timer with presets"><br>
  <img src="docs/previews/app-tasks.png" width="760" alt="Tasks with filters, sort and indicators"><br>
  <img src="docs/previews/app-statistics.png" width="760" alt="Statistics: weekly trend and focus by category"><br>
  <img src="docs/previews/app-backup.png" width="760" alt="Settings: backup and recovery"><br>
  <img src="docs/previews/app-history.png" width="760" alt="History with a date range">
</p>

The animated parts of the interface are rendered by the app's own drawing code (`python tools/render_previews.py`). FocusFlow is navigated with a **magnifying dock** and titles that animate letter by letter. These renders come straight from the app's own drawing code (`python tools/render_previews.py`):

<p align="center">
  <img src="docs/previews/dock-dark.png" width="640" alt="The dock, dark theme"><br>
  <img src="docs/previews/dock-light.png" width="640" alt="The dock, light theme">
</p>

<p align="center">
  <img src="docs/previews/timer-rings-dark.png" width="640" alt="Timer ring in focus, short-break and long-break colours"><br>
  <sub>The timer ring: tomato = focus, leaf green = short break, sky blue = long break</sub>
</p>

<p align="center">
  <img src="docs/previews/rotating-text-dark.png" width="760" alt="RotatingText effects: slide, flip, blur, scale, drop"><br>
  <sub>RotatingText frames – slide · flip · blur · scale · drop</sub>
</p>

<details>
<summary>Screenshots of the v1.0 interface (legacy)</summary>

<table>
  <tr>
    <td align="center"><img src="images/Dashboard.png" width="400"><br><b>Dashboard</b></td>
    <td align="center"><img src="images/Pomodoro.png" width="400"><br><b>Pomodoro Timer</b></td>
  </tr>
  <tr>
    <td align="center"><img src="images/Tasks.png" width="400"><br><b>Task Manager</b></td>
    <td align="center"><img src="images/Statistics 1.png" width="400"><br><b>Statistics</b></td>
  </tr>
  <tr>
    <td align="center"><img src="images/Calendar.png" width="400"><br><b>Calendar</b></td>
    <td align="center"><img src="images/History.png" width="400"><br><b>History</b></td>
  </tr>
</table>

These show the previous sidebar layout; v2.0 replaces it with the dock and a new visual design.
</details>

---

# ✨ What's new in 2.1

* **Data safety first.** Backup now, restore with validation, JSON export / import, a rolling daily automatic backup, and a safety copy before any restore, import, reset or schema upgrade. See [Backup and restore](#-backup-and-restore).
* **A more dependable timer.** Sessions are stamped with when they really ended (even if the window was frozen), finished sessions are retried if a save fails, and changing durations mid-phase can no longer corrupt the running phase. Reset, skip, switching phase and quitting ask first when a focus session would be lost.
* **Presets** (Classic, Short sprints, Deep work, Ultradian, plus your own) and a **weekly goal**.
* **Better tasks:** notes, checklists, repeating tasks (daily, weekdays, weekly, monthly), sort options, an *Overdue* filter, search across notes and checklist items, and a *suggested next task* that says why it was picked.
* **Dashboard and statistics from real data:** this-week comparison, weekly goal, recent activity, focus time by category, an 8-week trend, and insights that show the numbers behind each tip.
* **History and calendar:** date ranges, a CSV export of the filtered view, and completing tasks straight from the calendar's day panel.
* **Personalisation:** choose the notification sound, which kinds of notification you get, optional encouraging messages, and a motion level (Full / Reduced / Off).

See the [CHANGELOG](CHANGELOG.md) for details, including bugs fixed.

---

# ✨ What was new in 2.0

* **Dock navigation** with spring-physics magnification, hop-on-click, badges (open tasks, running timer), tooltips and right-click menus.
* **Animated text**: page titles and the dashboard headline use a letter-by-letter *RotatingText* (slide, flip, blur, scale and drop effects).
* **Cursor animation** (Windows): a comet trail, a magnetic ring that grows over clickable things, and click ripples.
* **A new timer**: a glowing progress ring in the colour of the current phase, confetti when you finish, the countdown in the window title, and keyboard shortcuts.
* **Native animated charts**: bars, donut and a 12-week activity heatmap. They replace Matplotlib and follow the theme.
* **Ctrl + K command palette**: jump to any page, run an action or find a task.
* **A real light theme**, a "System" option, and settings that persist.
* **Better task handling**: validated due dates with quick-pick chips, reopen finished tasks, status/category/priority filters.
* **A rewritten, tested core**: see the [CHANGELOG](CHANGELOG.md) for the bugs fixed (including a timer that ran at double speed after pausing).

---

# 📌 Features

✅ Pomodoro timer with focus, short-break and long-break cycles, presets, auto-start, and daily and weekly goals

✅ Task manager with categories, priorities, due dates, notes, checklists, repeating tasks, sorting and per-task session counts

✅ Dashboard with today's goal, weekly goal and comparison, a suggested next task, recent activity and achievements

✅ Statistics for Today / Week / Month / All: period comparison, focus time by category, an 8-week trend, an activity heatmap, local insights with their reasoning, and a Markdown summary export

✅ Calendar planner with priority dots, one-click "add task for this day" and completion from the day panel

✅ Session history grouped by day, searchable, with type and date-range filters

✅ Achievement and streak tracking

✅ Dark, Light or System theme; animations can be switched off

✅ Desktop notifications and sounds (both optional)

✅ CSV export of sessions (with task and category) and tasks (with notes, repeat and checklist progress); cells that look like spreadsheet formulas are neutralised

✅ Backup, validated restore, and JSON export / import

✅ SQLite storage, with automatic (and backed-up) upgrade of v1.x and 2.0 databases

> **About "insights":** the suggestions on the Statistics page are simple, transparent rules over your own history. They run locally. No AI service is involved.

---

# ⌨️ Keyboard shortcuts

| Keys | Action |
|------|--------|
| `Ctrl + K` | Command palette |
| `Ctrl + 1` … `Ctrl + 8` | Switch page |
| `Ctrl + N` | New task |
| `Space` | Start / pause the timer (on the Pomodoro page) |
| `R` / `S` | Reset / skip the current phase (asks first if a focus session is in progress) |
| `Esc` | Close the task editor |
| `Enter` | Save the task editor / add a checklist step |
| `Tab` / `Shift + Tab` | Move between controls (standard CustomTkinter behaviour) |

---

# 🚀 Installation

Requires **Python 3.10 or newer** (developed and tested on 3.12).

```bash
git clone https://github.com/rheillunio2-byte/PomodoroPA.git
cd PomodoroPA
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

`plyer` (desktop notifications) is optional. If it can't be installed, FocusFlow simply skips system notifications and keeps showing in-app toasts.

**Where is my data?** In `database/focusflow.db` next to the app when running from source, or in `%APPDATA%\FocusFlow` for a packaged build. Backups go to a `backups` folder beside the database. Set the `FOCUSFLOW_DB` environment variable to use a different file.

---

# 💾 Backup and restore

All of this is in **Settings → Backup & recovery**.

| Action | What it does |
|--------|--------------|
| **Back up now** | Writes a verified copy of the database to the `backups` folder (it is checked after writing and deleted if it fails the check). |
| **Restore from file…** | Pick a `.db` backup. FocusFlow validates it first (integrity check, required tables, not from a newer version), shows how many tasks and sessions it holds, asks you to confirm, **saves a copy of your current data**, builds a migrated copy of the backup and swaps it in in one step. If anything fails, your current data is untouched. 1.x and 2.0 backups are upgraded on the way in. |
| **Export all data (JSON)** | A portable file with tasks, checklist items, sessions, presets and settings. |
| **Import data (JSON)…** | **Adds** the file's contents. Nothing existing is changed or deleted, rows already present are skipped (so importing twice is harmless), and the whole import is validated first and applied all-or-nothing. |
| **Automatic daily backup** | On startup, if the last automatic backup is over a day old. Only the 7 newest *automatic* backups are kept. Manual and safety backups are never deleted by the app. |
| **Reset all data** | Writes a `before-reset` backup first and cancels if that fails. Restore it to undo. |

Backup file names look like `focusflow-<kind>-<date>-<time>.db`, where *kind* is `manual`, `auto`, `before-restore`, `before-import`, `before-reset` or `pre-migration-v0` (made automatically before an older database is upgraded).

To restore by hand, close FocusFlow and replace `focusflow.db` with a copy of a backup.

### Platform notes

| Feature | Windows | macOS / Linux |
|---------|:------:|:-------------:|
| Everything except the items below | ✅ | ✅ |
| Cursor animation overlay | ✅ | not available |
| Sounds | ✅ | macOS only (silent on Linux) |

### Build an executable (optional)

```bash
pip install pyinstaller
pyinstaller --noconfirm --windowed --name FocusFlow --collect-all customtkinter app.py
```

---

# 🧪 Running the tests

The test-suite needs nothing beyond the standard library and Pillow, and **no display**: the UI tests run against a small in-memory stand-in for Tk (`tests/fake_tk.py`).

```bash
python -m unittest discover -s tests -t .
```

**164 tests** (at the time of writing, all passing on Python 3.12). They use temporary databases and mock clocks, and the test package points the whole process at a throw-away database, so a test can never touch your real `focusflow.db`.

| File | Covers |
|------|--------|
| `test_services.py` | v1 migration, settings, tasks, timer, statistics, calendar, history, exports |
| `test_features.py` | 2.1 services: timer pause / resume / reset / skip / long-break cycle / overrun, presets, task notes / subtasks / recurrence / search / sort, schema migration and the pre-migration snapshot, backup, restore (including failure paths), JSON import / export, analytics, insights, settings persistence, CSV safety |
| `test_ui_features.py` | the 2.1 interface wiring: confirmations, save retry, settings backup / restore flows, task editor, history, calendar |
| `test_ui_smoke.py`, `test_engine.py` | every page, the dock, the cursor overlay, palette contrast, rendering engines |

> **What "tested" means here.** The automated tests are *headless*: they prove logic and wiring, not appearance. In addition, for this release the real application (real CustomTkinter on Tk 8.6, under a virtual X display) was launched with demo data, every page was opened and captured, and a real timer was run to completion with no Tk errors. That is where the screenshots above come from. It is not a substitute for using the app yourself on Windows or macOS, which has **not** been done: the cursor overlay, notifications, sounds, high-DPI scaling and window-manager behaviour were not exercised.

---

# 📂 Project structure

```text
PomodoroPA/
├── app.py                  # entry point
├── config.py               # name/version, paths, task vocabularies
├── requirements.txt
├── database/               # focusflow.db (created on first run) and backups/
├── services/               # business logic – no UI imports
│   ├── db.py               #   the one place that opens SQLite + migrations
│   ├── pomodoro_service.py #   timer state machine (clock-injectable)
│   ├── task_service.py  settings_service.py  session_service.py  preset_service.py
│   ├── backup_service.py   #   backup / restore / JSON export + import (validated, safety copies)
│   ├── analytics_service.py #  comparisons, trends, goals, recent activity
│   ├── statistics_service.py  chart_service.py  dashboard_service.py  message_service.py
│   ├── achievement_service.py  streak_service.py  insight_service.py
│   ├── calendar_service.py  history_service.py  export_service.py
│   └── notification_service.py  sound_service.py  data_service.py
├── ui/
│   ├── main_window.py      # shell: header, pages, dock, toasts, shortcuts
│   ├── *_page.py           # dashboard, pomodoro, tasks, statistics, calendar, history, settings, about
│   ├── theme.py            # light/dark state, fonts, DPI scale
│   ├── anim.py             # tween + frame-loop scheduler (honours "Animations")
│   ├── engine/             # PURE Python (no Tk): physics + Pillow rendering
│   │   ├── dock_engine.py  dock_render.py      # Dock
│   │   ├── text_engine.py                      # RotatingText
│   │   ├── ring_render.py  icons.py  logo.py  palette.py  motion.py  colors.py  fonts.py
│   └── widgets/            # thin Tk wrappers that blit engine frames
│       ├── dock.py  rotating_text.py  ring.py  charts.py  month_grid.py
│       ├── cursor_fx.py  command_palette.py  components.py
├── tests/                  # unittest suite + fake_tk.py (see "Running the tests")
├── tools/render_previews.py
├── docs/                   # CONTRIBUTING.md and generated previews
├── images/                 # legacy v1 screenshots
├── CHANGELOG.md  LICENSE  README.md
```

---

# 🧩 How the Dock and RotatingText work

Both started life as [React Bits](https://reactbits.dev) components (`<Dock />` and `<RotatingText />`). React can't run inside a CustomTkinter window, so they were **re-implemented natively in Python** rather than embedded: same props, effects, spring constants and easing curves, but computed in `ui/engine/` and drawn with Pillow.

* The engines are plain Python, which is why they can be unit-tested and previewed without a display.
* Each widget is a small canvas that shows one Pillow frame per tick.
* "Animations" in Settings turns all of it into instant state changes.

React Bits is a separate project with its own licence; check its terms if you reuse the original components.

---

# ⚠️ Known limitations

* The cursor overlay, notifications and sounds are Windows-first; sounds are silent on Linux and the overlay is unavailable outside Windows.
* "Reduced motion" is a setting inside FocusFlow. It does not read the operating system's reduced-motion preference.
* Repeating tasks create the next task when you complete one. Reopening a completed repeating task does not remove the task it already created. A monthly task on the 31st becomes the 30th (or 28th) after a short month and stays there.
* A session that is still in progress when the app is killed or the computer loses power is not recovered; only finished sessions are stored.
* JSON import only adds data. To replace everything, restore a backup.
* The layout was only checked at the default 1360 × 860 window. Very small windows or unusual display scaling have not been tested and may clip content.
* Statistics count only **completed** sessions. Abandoned sessions are not recorded, so there is no completion-rate figure.
* The preview screenshots use demo data and were captured on Linux, not on Windows.

---

# 🔮 Future improvements

* Optional OS-level reduced-motion detection
* Recovering an interrupted session after a crash
* Subtask reordering and drag-and-drop
* Export of statistics to PDF
* Per-category daily goals

---

# 👨‍💻 Developer

**Rheil Evans T. Lunio**

Computer Science Student

University of Science and Technology of Southern Philippines (USTP)

---

# 🤝 Contributing

Contributions, suggestions and improvements are welcome! Please read [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) before opening a pull request.

---

# 📄 License

Released under the **MIT License**. See [LICENSE](LICENSE) for details.
