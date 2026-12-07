"""Follow Engine window (start.bat / start-all.bat): http://localhost:8503 with two pages in the sidebar."""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="Follow Engine", page_icon=":material/person_add:", layout="wide")

page = st.navigation(
    [
        st.Page("app_pages/follow.py", title="Follow", icon=":material/person_add:", default=True,
                help="Load your sheet, check Chrome, start or stop a follow run, see every account and export "
                     "the follow list."),
        st.Page("app_pages/monitor.py", title="Live monitor", icon=":material/monitor_heart:", url_path="monitor",
                help="What the run is doing right now: the account, the step, the wait countdown, today's numbers "
                     "against every limit, and the run log."),
        st.Page("app_pages/settings.py", title="Settings", icon=":material/tune:", url_path="settings",
                help="Change your Instagram handle, the daily limits, likes per account, the random waits and the "
                     "active hours. Saved for this computer only."),
    ],
    position="sidebar",
)
st.title(page.title)
page.run()
