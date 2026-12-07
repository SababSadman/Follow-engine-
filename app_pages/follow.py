"""Follow page: sheets, Chrome check, start/stop, the follow table and exports."""
from pathlib import Path

from follow import ui

ui.render(Path(__file__).resolve().parent.parent)
