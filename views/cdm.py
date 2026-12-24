"""Page 1: the client's 0450 prices."""

import streamlit as st

from rule_engine import ED_VISIT_CODES
from rule_engine import price_collisions
from state import current_cdm
from state import md
from state import reset_cdm

st.title('CDM')
st.markdown(
    md(
        "Enter the client's 0450 prices as of the date of service. The rule reads every 0450 line on the "
        'claim against these prices. A $0 price means the client does not bill that service, so the rule skips it.'
    )
)
st.caption('The prices filled in are samples. Replace them with your CDM.')


def price_input(column, label: str, key: str, help_text: str | None = None) -> None:
    column.number_input(label, key=key, min_value=0.0, step=100.0, format='%.2f', help=help_text)


with st.container(border=True):
    st.subheader('Trauma activation')
    st.caption('Revenue code 0450 with no HCPCS. Arrival without prenotification.')
    full, partial, evaluation = st.columns(3)
    price_input(full, 'Full', 'cdm_full')
    price_input(partial, 'Partial', 'cdm_partial')
    price_input(evaluation, 'Evaluation', 'cdm_evaluation')

with st.container(border=True):
    st.subheader('Critical care')
    st.caption('Revenue code 0450.')
    first, additional, _ = st.columns(3)
    price_input(first, '99291: first 30 to 74 minutes', 'cdm_99291', 'Billed once when the registry shows 30 minutes or more.')
    price_input(
        additional,
        '99292: each additional 30 minutes',
        'cdm_99292',
        'Billed for each started 30 minutes beyond 74 minutes: 75-104 minutes = 1 unit, 105-134 = 2 units.',
    )

with st.container(border=True):
    st.subheader('ED visit (E/M)')
    st.caption('Revenue code 0450. A 0450 line at exactly one of these prices is read as an ED visit, not as trauma.')
    for column, code in zip(st.columns(len(ED_VISIT_CODES)), ED_VISIT_CODES):
        price_input(column, code, f'cdm_{code}')

for warning in price_collisions(current_cdm()):
    st.warning(md(warning), icon=':material/warning:')

left, right = st.columns([1, 3], vertical_alignment='center')
left.button('Reset to sample prices', on_click=reset_cdm, icon=':material/restart_alt:')
right.page_link('views/scenario.py', label='Next: 2. Scenario and finding', icon=':material/arrow_forward:')
