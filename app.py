"""Job Board UI — entry point.

Run this (or double-click ``open_app.bat``) to open the window. It is the
*visible* half of the two-process design and only ever reads/marks the SQLite
store the background ``job_monitor.py`` writes. It does not scrape.

  python app.py
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import messagebox

import db
from config import config
from ui import MainWindow

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    # Ensure the schema/migrations exist even if the app is opened before the
    # monitor has ever run, so the queries don't hit a missing table/column.
    db.init_db(config.db_file)

    root = tk.Tk()
    try:
        MainWindow(root)
    except Exception as exc:
        logger.exception("Failed to build the window: %s", exc)
        messagebox.showerror("Job Board", f"Failed to start: {exc}")
        return
    root.mainloop()


if __name__ == "__main__":
    main()
