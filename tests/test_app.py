"""Smoke tests: run the pages headless with Streamlit's AppTest."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / 'app.py')
SCENARIO = 'views/scenario.py'
CDM = 'views/cdm.py'


def start() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    return at


def on_scenario() -> AppTest:
    at = start()
    at.switch_page(SCENARIO).run()
    assert not at.exception
    return at


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def load(at: AppTest, example_index: int) -> None:
    at.selectbox(key='example_choice').set_value(example_index).run()
    button(at, 'Load').click().run()
    assert not at.exception


def statuses(at: AppTest) -> list[str]:
    return [box.value for box in at.success] + [box.value for box in at.error]


def line_ids(at: AppTest) -> list[int]:
    return list(at.session_state['line_ids'])


def test_cdm_page_is_the_first_page():
    at = start()

    assert at.title[0].value == 'CDM'
    assert at.number_input(key='cdm_partial').value == 14500.06


def test_scenario_page_starts_with_the_client_claim_0450_line_only():
    at = on_scenario()

    assert len(line_ids(at)) == 1
    only = line_ids(at)[0]
    assert at.text_input(key=f'line_{only}_hcpcs').value == '99291'
    assert at.number_input(key=f'line_{only}_amount').value == 36774.79
    assert statuses(at) == ['Captured', 'Captured']
    assert any('16,374.60' in box.value for box in at.info)


def test_load_an_example_below_the_expected_amount():
    at = on_scenario()
    load(at, 4)

    assert [box.value for box in at.success] == ['Captured']
    assert ['2,400.19' in box.value for box in at.error] == [True]


def test_add_a_service_line():
    at = on_scenario()
    load(at, 3)  # activation alone at the exact Partial price: critical care uncaptured
    assert any('5,900.13' in box.value for box in at.error)

    button(at, 'Add service line').click().run()
    new = line_ids(at)[-1]
    assert len(line_ids(at)) == 2
    at.text_input(key=f'line_{new}_hcpcs').set_value('99291').run()
    at.number_input(key=f'line_{new}_amount').set_value(5900.13).run()

    assert not at.exception
    assert statuses(at) == ['Captured', 'Captured']


def test_remove_a_service_line():
    at = on_scenario()
    load(at, 2)  # separate exact lines: both captured
    second = line_ids(at)[1]

    next(b for b in at.button if b.key == f'remove_line_{second}').click().run()

    assert not at.exception
    assert len(line_ids(at)) == 1
    assert f'line_{second}_amount' not in at.session_state
    assert any('5,900.13' in box.value for box in at.error)


def test_line_edits_are_kept_across_pages():
    at = on_scenario()
    load(at, 4)
    only = line_ids(at)[0]
    at.number_input(key=f'line_{only}_amount').set_value(19000.00).run()
    at.switch_page(CDM).run()
    at.switch_page(SCENARIO).run()

    assert not at.exception
    assert at.number_input(key=f'line_{only}_amount').value == 19000.00
    assert any('1,400.19' in box.value for box in at.error)


def test_rule_option_changes_the_finding():
    at = on_scenario()
    load(at, 4)
    at.slider(key='opt_acceptance_pct').set_value(80).run()

    assert not at.exception
    assert statuses(at) == ['Captured', 'Captured']


def test_cdm_price_is_kept_across_pages():
    at = start()
    at.number_input(key='cdm_partial').set_value(15000.00).run()
    at.switch_page(SCENARIO).run()
    at.switch_page(CDM).run()

    assert not at.exception
    assert at.number_input(key='cdm_partial').value == 15000.00


def test_price_collision_warning():
    at = start()
    at.number_input(key='cdm_99291').set_value(14500.06).run()

    assert any('same price' in box.value for box in at.warning)


def sidebar_notes(at: AppTest) -> list[str]:
    return [m.value for m in at.sidebar.markdown] + [c.value for c in at.sidebar.caption]


def test_sidebar_says_when_an_option_is_not_used():
    at = on_scenario()  # the client claim: the 0450 total covers the expected amount

    notes = sidebar_notes(at)
    assert sum('Not used in this scenario' in note for note in notes) == 3
    assert not any('Used:' in note for note in notes)


def test_sidebar_says_when_an_option_is_used():
    at = on_scenario()
    load(at, 4)  # $18,000, no HCPCS

    notes = sidebar_notes(at)
    assert sum('Used:' in note for note in notes) == 2
    assert any('ED visit price' in note and 'Not used' in note for note in notes)
