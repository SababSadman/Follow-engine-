"""Settings page: Instagram handle, daily limits, likes per account, random waits, active hours, safety."""
from pathlib import Path

from follow import settings_ui

settings_ui.render(Path(__file__).resolve().parent.parent)
