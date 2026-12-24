"""Page 2: registry and 837I input, and the finding."""

import pandas as pd
import streamlit as st

from examples import EXAMPLES
from rule_engine import ACCEPTANCE_OPTION
from rule_engine import CAPTURED
from rule_engine import ED_VISIT_OPTION
from rule_engine import LEVEL_MISMATCH
from rule_engine import LEVELS
from rule_engine import NOT_EXPECTED
from rule_engine import NOT_IN_REGISTRY
from rule_engine import SHORTFALL_COMBINED
from rule_engine import SHORTFALL_OPTION
from rule_engine import SHORTFALL_TO_ACTIVATION
from rule_engine import SHORTFALL_TO_CC
from rule_engine import UNCAPTURED
from rule_engine import OptionEffect
from rule_engine import ServiceFinding
from rule_engine import describe_expected
from rule_engine import evaluate
from rule_engine import expected_charges
from rule_engine import fmt
from state import add_line
from state import claim_lines
from state import current_cdm
from state import current_options
from state import current_registry
from state import line_key
from state import load_example
from state import md
from state import remove_line

ROW_HEIGHT = 35
MAX_VISIBLE_ROWS = 25


def table_height(rows: int) -> int:
    """Show every row, up to MAX_VISIBLE_ROWS, plus the header."""
    return (min(max(rows, 1), MAX_VISIBLE_ROWS) + 1) * ROW_HEIGHT + 3


SHORTFALL_LABELS = {
    SHORTFALL_TO_CC: 'Critical care (activation is read first)',
    SHORTFALL_TO_ACTIVATION: 'Activation (critical care is read first)',
    SHORTFALL_COMBINED: 'Both, as one shared shortfall',
}

STATUS_BOX = {
    CAPTURED: (st.success, ':material/check_circle:'),
    UNCAPTURED: (st.error, ':material/cancel:'),
    LEVEL_MISMATCH: (st.warning, ':material/warning:'),
    NOT_IN_REGISTRY: (st.warning, ':material/warning:'),
    NOT_EXPECTED: (st.info, ':material/info:'),
}

RULE_STEPS = """
1. **Expected amount.** The activation price for the registry level, plus critical care: 99291 from 30 minutes,
   and 99292 for each started 30 minutes beyond 74 minutes.
2. **Exact matches first.** A 0450 line with no HCPCS at exactly an activation price is the activation.
   A 0450 line at exactly the 99291 price, or at the 99292 price × units, is critical care.
   A 0450 line at exactly an ED visit price (99281-99285) is an ED visit, not trauma.
3. **Rolled-up 0450 total.** Every other 0450 line is a rolled-up line. The rule adds them up and compares
   the total with what the exact matches did not explain.
4. **Too small to hold it.** A service whose price is more than the rolled-up total cannot be inside it.
   That service is uncaptured at its full price. A line coded 99291 or 99292 still shows that critical care is billed.
5. **At or above the expected amount** (or at the acceptance % set in the sidebar): captured.
   The extra amount is accepted as other ED charges in the same line.
6. **Below the expected amount:** uncaptured for the shortfall. When a line carries 99291 or 99292,
   critical care is covered first and the shortfall is on activation. Otherwise the sidebar option decides.
7. **Other lines.** Only 0450 lines matter. Other revenue codes on the claim do not change the finding.
"""

# --------------------------------------------------------------------------- #
# Inputs                                                                      #
# --------------------------------------------------------------------------- #

st.title('Scenario and finding')
st.caption('Trauma arrival without prenotification: every trauma charge bills under revenue code 0450.')

with st.expander('How the rule reads the 0450 lines'):
    st.markdown(RULE_STEPS)

with st.container(border=True):
    pick, load = st.columns([5, 1], vertical_alignment='bottom')
    pick.selectbox(
        'Example',
        options=range(len(EXAMPLES)),
        format_func=lambda index: EXAMPLES[index].name,
        key='example_choice',
    )
    load.button('Load', on_click=load_example, icon=':material/download:', width='stretch')
    st.caption(md(EXAMPLES[int(st.session_state.example_choice)].description))

cdm = current_cdm()

with st.container(border=True):
    st.subheader('Registry')
    level_column, minutes_column = st.columns(2)
    level_column.selectbox(
        'Trauma activation level',
        options=['', *LEVELS],
        format_func=lambda level: level or 'No activation',
        key='reg_level',
    )
    minutes_column.number_input('Critical care minutes', min_value=0, max_value=1440, step=5, key='reg_cc_minutes')

    registry = current_registry()
    expected = expected_charges(registry, cdm)
    parts = describe_expected(expected, registry)
    if parts:
        st.markdown(md(f'**Expected:** {" + ".join(parts)} = **{fmt(expected.total)}**'))
    else:
        st.markdown('**Expected:** nothing. The registry shows no activation and less than 30 minutes of critical care.')

LINE_COLUMN_WIDTHS = [0.4, 1, 1.6, 1, 1.6, 0.5]

with st.container(border=True):
    st.subheader('837I service lines: revenue code 0450')
    st.caption('Enter each 0450 line as billed. Leave CPT/HCPCS blank when the line has none.')

    line_ids = list(st.session_state.line_ids)
    if line_ids:
        for column, heading in zip(st.columns(LINE_COLUMN_WIDTHS), ['#', 'Revenue code', 'CPT/HCPCS', 'Units', 'Amount', '']):
            column.markdown(f'**{heading}**' if heading else '')
        for number, line_id in enumerate(line_ids, start=1):
            index, revenue, hcpcs, units, amount, remove = st.columns(LINE_COLUMN_WIDTHS, vertical_alignment='center')
            index.markdown(str(number))
            revenue.markdown('0450')
            hcpcs.text_input('CPT/HCPCS', key=line_key(line_id, 'hcpcs'), max_chars=12, placeholder='None', label_visibility='collapsed')
            units.number_input('Units', key=line_key(line_id, 'units'), min_value=1, step=1, label_visibility='collapsed')
            amount.number_input(
                'Amount', key=line_key(line_id, 'amount'), min_value=0.0, step=100.0, format='%.2f', label_visibility='collapsed'
            )
            remove.button(
                '', key=f'remove_line_{line_id}', icon=':material/delete:', help='Remove this line', on_click=remove_line, args=(line_id,)
            )
    else:
        st.caption('No 0450 lines. Add a service line.')

    st.button('Add service line', icon=':material/add:', on_click=add_line)

# --------------------------------------------------------------------------- #
# Finding                                                                     #
# --------------------------------------------------------------------------- #

result = evaluate(registry, claim_lines(), cdm, current_options())


# --------------------------------------------------------------------------- #
# Sidebar: the open questions                                                 #
# --------------------------------------------------------------------------- #
# Drawn after the evaluation, so each option can say whether this scenario uses it.
# The evaluation reads the options from session state, which already holds the
# value the reviewer just picked.


def option_note(effect: OptionEffect) -> None:
    if effect.used:
        st.markdown(md(f':green[:material/check_circle: {effect.note}]'))
    else:
        st.caption(md(f':material/remove_circle_outline: {effect.note}'))


with st.sidebar:
    st.header('Rule options')
    st.caption(
        md(
            'These are the open questions. An option changes the finding only when the scenario needs it: '
            'the note under each option tells you if it does. Try the $18,000 examples.'
        )
    )
    st.slider(
        'Accept a rolled-up 0450 total at this % of the expected amount or more',
        min_value=50,
        max_value=100,
        step=5,
        format='%d%%',
        key='opt_acceptance_pct',
    )
    option_note(result.option_effects[ACCEPTANCE_OPTION])
    st.radio(
        'When the 0450 total is short and no line shows which service is short, the shortfall goes to',
        options=list(SHORTFALL_LABELS),
        format_func=SHORTFALL_LABELS.get,
        key='opt_shortfall_to',
    )
    option_note(result.option_effects[SHORTFALL_OPTION])
    st.checkbox(
        'Read a 0450 line at exactly an ED visit price (99281-99285) as an ED visit, not trauma',
        key='opt_exclude_ed',
    )
    option_note(result.option_effects[ED_VISIT_OPTION])

st.divider()
st.header('Finding')

total_expected, total_0450, total_rolled_up, total_missing = st.columns(4)
total_expected.metric('Expected', fmt(result.expected_total), border=True)
total_0450.metric('Billed on 0450', fmt(result.billed_0450_total), border=True)
total_rolled_up.metric('Rolled-up 0450 total', fmt(result.rolled_up_total), border=True, help='0450 lines that no exact match explains.')
total_missing.metric('Missing', fmt(result.missing_total), border=True)


def show_finding(column, finding: ServiceFinding) -> None:
    with column.container(border=True):
        st.subheader(finding.service)
        status = finding.status
        if finding.missing > 0:
            status += f': missing {fmt(finding.missing)}'
            if finding.shared_shortfall:
                status += ' (shared with the other service)'
        box, icon = STATUS_BOX[finding.status]
        box(md(status), icon=icon)

        expected_column, basis_column = st.columns(2)
        expected_column.markdown(md(f'**Expected:** {fmt(finding.expected)}'))
        if finding.basis:
            basis_column.markdown(f'**Basis:** {finding.basis}')

        st.markdown('**Reason**')
        st.markdown(md('\n'.join(f'- {reason}' for reason in finding.reasons)))


activation_column, cc_column = st.columns(2)
show_finding(activation_column, result.activation)
show_finding(cc_column, result.critical_care)

for note in result.notes:
    st.info(md(note), icon=':material/info:')

st.subheader('How each 0450 line was read')
if result.lines:
    st.dataframe(
        pd.DataFrame(
            [
                {
                    '#': number,
                    'CPT/HCPCS': reading.line.hcpcs or 'None',
                    'Units': reading.line.units,
                    'Amount': fmt(reading.line.amount),
                    'Read as': reading.read_as,
                }
                for number, reading in enumerate(result.lines, start=1)
            ]
        ),
        hide_index=True,
        width='stretch',
        height=table_height(len(result.lines)),
    )
else:
    st.caption('No 0450 lines entered.')
