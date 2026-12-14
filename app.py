"""FocusFlow entry point:  python app.py"""
from __future__ import annotations

import sys


def main() -> None:
    from services import db

    try:
        db.init_db()
    except db.DatabaseTooNewError as error:
        _fatal("FocusFlow can't open this database", str(error))
        return
    except Exception as error:                      # unreadable / damaged file
        _fatal("FocusFlow couldn't open its database",
               f"{error}\n\nYour data file has not been changed. Restore a backup from the "
               "backups folder next to it, or move the file aside to start fresh.")
        return

    from ui.main_window import MainWindow
    MainWindow().mainloop()


def _fatal(title: str, message: str) -> None:
    """Show a plain dialog (the main window can't start) and exit with an error."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(title, message)
        root.destroy()
    except Exception:
        print(f"{title}\n{message}", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
