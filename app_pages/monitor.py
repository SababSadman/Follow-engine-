"""Live monitor page: the current account and step, waits, today's counts, limits, recent actions and log."""
from pathlib import Path

from follow import monitor_ui

monitor_ui.render(Path(__file__).resolve().parent.parent)
