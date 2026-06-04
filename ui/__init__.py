"""tkinter UI package for the Job Board app.

``app.py`` (project root) is the entry point; it constructs a Tk root and hands
it to :class:`ui.main_window.MainWindow`.
"""

from .main_window import MainWindow

__all__ = ["MainWindow"]
