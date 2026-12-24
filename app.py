"""0450 rule review: a two-page app for the client to test the rule.

Run: streamlit run app.py
"""

import streamlit as st

from state import init_state

st.set_page_config(page_title='0450 Rule Review', page_icon=':material/rule:', layout='wide')

init_state()

page = st.navigation(
    [
        st.Page('views/cdm.py', title='1. CDM', icon=':material/price_change:', default=True),
        st.Page('views/scenario.py', title='2. Scenario and finding', icon=':material/fact_check:'),
    ]
)
page.run()
