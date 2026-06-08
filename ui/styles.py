"""Visual constants for the tkinter UI.

A single dark palette + font set, imported by the window and card widgets so the
look stays consistent and is tweakable from one place.
"""

from __future__ import annotations

# ─── Colours ───
BG = "#1e1e2e"            # window background
CARD_BG = "#2a2a3e"       # job card background
CARD_BG_UNREAD = "#33334d"  # slightly lifted bg for yesterday's unread cards
ACCENT = "#4A90E2"        # unread accent stripe / primary buttons
ACCENT_HOVER = "#5b9ee8"
DIVIDER = "#3a3a52"       # hour-divider line / separators
TEXT_PRIMARY = "#e0e0e0"
TEXT_SECONDARY = "#888888"
SOURCE_BADGE_BG = "#3a3a52"
CLICKED_FG = "#5fce7e"     # "✓ Clicked" badge — opened by the user
UNCLICKED_FG = "#888888"   # "○ Not clicked" badge — surfaced but not opened

# ─── Fonts ───
FONT_HEADER = ("Segoe UI", 14, "bold")
FONT_SECTION = ("Segoe UI", 12, "bold")
FONT_TITLE = ("Segoe UI", 11, "bold")
FONT_BODY = ("Segoe UI", 10)
FONT_SMALL = ("Segoe UI", 9)

# ─── Layout ───
WINDOW_SIZE = "700x800"
WINDOW_MIN = (480, 500)
PAD = 12          # outer padding
CARD_PAD_X = 14
CARD_PAD_Y = 10
ACCENT_STRIPE_W = 4
