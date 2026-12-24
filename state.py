"""Session state shared by the two pages."""

from __future__ import annotations

import streamlit as st

from examples import EXAMPLES
from rule_engine import ED_VISIT_CODES
from rule_engine import REVENUE_CODE_0450
from rule_engine import SHORTFALL_TO_CC
from rule_engine import Cdm
from rule_engine import ClaimLine
from rule_engine import Registry
from rule_engine import RuleOptions
from rule_engine import money

SAMPLE_CDM: dict[str, float] = {
    'cdm_full': 21800.00,
    'cdm_partial': 14500.06,
    'cdm_evaluation': 6200.00,
    'cdm_99291': 5900.13,
    'cdm_99292': 2950.00,
    'cdm_99281': 250.00,
    'cdm_99282': 600.00,
    'cdm_99283': 1150.00,
    'cdm_99284': 2100.00,
    'cdm_99285': 3200.00,
}

DEFAULTS: dict[str, object] = {
    **SAMPLE_CDM,
    'reg_level': EXAMPLES[0].activation_level,
    'reg_cc_minutes': EXAMPLES[0].cc_minutes,
    'opt_acceptance_pct': 100,
    'opt_shortfall_to': SHORTFALL_TO_CC,
    'opt_exclude_ed': True,
    'example_choice': 0,
}

# Each 0450 line is three inputs, keyed line_<id>_<field>.
LINE_KEY_PREFIX = 'line_'
LINE_FIELDS = ('hcpcs', 'units', 'amount')


def init_state() -> None:
    """Fill the defaults once, and keep every input when the user moves between pages.

    Streamlit drops the value of an input that the current page does not show.
    Writing each value back to itself on every run keeps it.
    """
    for key, value in DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = value
        st.session_state[key] = st.session_state[key]

    if 'line_ids' not in st.session_state:
        set_lines(EXAMPLES[0].lines(current_cdm()))
    for key in [k for k in st.session_state if str(k).startswith(LINE_KEY_PREFIX)]:
        st.session_state[key] = st.session_state[key]


def current_cdm() -> Cdm:
    s = st.session_state
    return Cdm(
        activation={
            'Full': money(s.cdm_full),
            'Partial': money(s.cdm_partial),
            'Evaluation': money(s.cdm_evaluation),
        },
        cc_first=money(s.cdm_99291),
        cc_additional=money(s.cdm_99292),
        ed_visit={code: money(s[f'cdm_{code}']) for code in ED_VISIT_CODES},
    )


def current_registry() -> Registry:
    return Registry(activation_level=st.session_state.reg_level or '', cc_minutes=int(st.session_state.reg_cc_minutes or 0))


def current_options() -> RuleOptions:
    return RuleOptions(
        acceptance_pct=int(st.session_state.opt_acceptance_pct),
        shortfall_to=st.session_state.opt_shortfall_to,
        exclude_ed_visit_lines=bool(st.session_state.opt_exclude_ed),
    )


def line_key(line_id: int, field: str) -> str:
    return f'{LINE_KEY_PREFIX}{line_id}_{field}'


def _append_line(hcpcs: str = '', units: int = 1, amount: float = 0.0) -> None:
    line_id = st.session_state.get('next_line_id', 0)
    st.session_state.next_line_id = line_id + 1
    st.session_state[line_key(line_id, 'hcpcs')] = hcpcs
    st.session_state[line_key(line_id, 'units')] = int(units)
    st.session_state[line_key(line_id, 'amount')] = float(amount)
    st.session_state.line_ids = [*st.session_state.get('line_ids', []), line_id]


def _drop_line_keys(line_id: int) -> None:
    for field in LINE_FIELDS:
        st.session_state.pop(line_key(line_id, field), None)


def set_lines(rows: list[dict[str, object]]) -> None:
    for line_id in st.session_state.get('line_ids', []):
        _drop_line_keys(line_id)
    st.session_state.line_ids = []
    for row in rows:
        _append_line(str(row.get('hcpcs', '')), int(row.get('units', 1)), float(row.get('amount', 0.0)))


def add_line() -> None:
    _append_line()


def remove_line(line_id: int) -> None:
    _drop_line_keys(line_id)
    st.session_state.line_ids = [i for i in st.session_state.line_ids if i != line_id]


def claim_lines() -> list[ClaimLine]:
    s = st.session_state
    return [
        ClaimLine.from_raw(
            REVENUE_CODE_0450,
            s.get(line_key(line_id, 'hcpcs'), ''),
            s.get(line_key(line_id, 'units'), 1),
            s.get(line_key(line_id, 'amount'), 0.0),
        )
        for line_id in s.line_ids
    ]


def load_example() -> None:
    example = EXAMPLES[int(st.session_state.example_choice)]
    st.session_state.reg_level = example.activation_level
    st.session_state.reg_cc_minutes = example.cc_minutes
    set_lines(example.lines(current_cdm()))


def reset_cdm() -> None:
    for key, value in SAMPLE_CDM.items():
        st.session_state[key] = value


def md(text: str) -> str:
    """Streamlit reads $...$ as math. Escape dollar signs in text shown as Markdown."""
    return text.replace('$', r'\$')
