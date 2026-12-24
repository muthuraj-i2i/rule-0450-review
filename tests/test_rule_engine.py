from decimal import Decimal

import pytest

from rule_engine import CAPTURED
from rule_engine import LEVEL_MISMATCH
from rule_engine import NOT_EXPECTED
from rule_engine import NOT_IN_REGISTRY
from rule_engine import SHORTFALL_COMBINED
from rule_engine import SHORTFALL_TO_ACTIVATION
from rule_engine import UNCAPTURED
from rule_engine import ClaimLine
from rule_engine import Cdm
from rule_engine import Registry
from rule_engine import RuleOptions
from rule_engine import cc_increments
from rule_engine import evaluate
from rule_engine import price_collisions

D = Decimal

CDM = Cdm(
    activation={'Full': D('21800.00'), 'Partial': D('14500.06'), 'Evaluation': D('6200.00')},
    cc_first=D('5900.13'),
    cc_additional=D('2950.00'),
    ed_visit={'99281': D('250.00'), '99282': D('600.00'), '99283': D('1150.00'), '99284': D('2100.00'), '99285': D('3200.00')},
)
PARTIAL_45 = Registry(activation_level='Partial', cc_minutes=45)


def line(revenue_code, amount, hcpcs='', units=1):
    return ClaimLine.from_raw(revenue_code, hcpcs, units, amount)


def run(lines, registry=PARTIAL_45, cdm=CDM, **options):
    return evaluate(registry, lines, cdm, RuleOptions(**options))


class TestRolledUpAtOrAboveExpected:
    def test_client_claim_with_99291_on_the_rolled_up_line(self):
        result = run([line('0450', '36774.79', '99291')])

        assert result.activation.status == CAPTURED
        assert result.critical_care.status == CAPTURED
        assert result.rolled_up_total == D('36774.79')
        assert result.missing_total == 0
        assert any('$16,374.60' in note for note in result.notes)

    def test_other_revenue_codes_are_not_read(self):
        # 0351 / 70450 has "0450" in its HCPCS but is not a 0450 line.
        result = run([line('0351', '2199.17', '70450'), line('0352', '7011.67', '74177'), line('0450', '36774.79', '99291')])

        assert result.billed_0450_total == D('36774.79')
        assert result.lines[0].read_as.startswith('Not revenue code 0450')
        assert result.activation.status == CAPTURED

    def test_client_rule_example_one_line_no_hcpcs(self):
        result = run([line('0450', '21728.88')])

        assert result.activation.status == CAPTURED
        assert result.critical_care.status == CAPTURED
        assert any('$1,328.69' in reason for reason in result.activation.reasons)

    def test_separate_lines_at_exact_prices(self):
        result = run([line('0450', '14500.06'), line('0450', '5900.13', '99291')])

        assert result.activation.status == CAPTURED
        assert result.activation.basis == 'Exact match'
        assert result.critical_care.status == CAPTURED
        assert result.critical_care.basis == 'Exact match'
        assert result.rolled_up_total == 0


class TestRolledUpBelowExpected:
    def test_no_hcpcs_shortfall_goes_to_cc_by_default(self):
        result = run([line('0450', '18000.00')])

        assert result.activation.status == CAPTURED
        assert result.critical_care.status == UNCAPTURED
        assert result.critical_care.missing == D('2400.19')
        assert result.missing_total == D('2400.19')
        assert result.notes == []

    def test_no_hcpcs_shortfall_to_activation_option(self):
        result = run([line('0450', '18000.00')], shortfall_to=SHORTFALL_TO_ACTIVATION)

        assert result.critical_care.status == CAPTURED
        assert result.activation.status == UNCAPTURED
        assert result.activation.missing == D('2400.19')

    def test_no_hcpcs_shortfall_combined_option(self):
        result = run([line('0450', '18000.00')], shortfall_to=SHORTFALL_COMBINED)

        assert result.activation.status == UNCAPTURED
        assert result.critical_care.status == UNCAPTURED
        assert result.activation.shared_shortfall and result.critical_care.shared_shortfall
        assert result.missing_total == D('2400.19')

    @pytest.mark.parametrize('shortfall_to', ['cc', 'activation', 'combined'])
    def test_99291_on_the_line_puts_the_shortfall_on_activation(self, shortfall_to):
        result = run([line('0450', '18000.00', '99291')], shortfall_to=shortfall_to)

        assert result.critical_care.status == CAPTURED
        assert result.activation.status == UNCAPTURED
        assert result.activation.missing == D('2400.19')
        assert result.missing_total == D('2400.19')

    def test_acceptance_level_80_percent(self):
        result = run([line('0450', '18000.00')], acceptance_pct=80)

        assert result.activation.status == CAPTURED
        assert result.critical_care.status == CAPTURED
        assert result.missing_total == 0
        assert any('88.2%' in reason for reason in result.activation.reasons)

    def test_below_both_prices_reads_as_other_ed_charges(self):
        result = run([line('0450', '3000.00')])

        assert result.activation.status == UNCAPTURED
        assert result.activation.missing == D('14500.06')
        assert result.critical_care.status == UNCAPTURED
        assert result.critical_care.missing == D('5900.13')
        assert result.missing_total == D('20400.19')
        assert any('$3,000.00' in note for note in result.notes)

    def test_below_activation_price_only(self):
        result = run([line('0450', '10000.00')])

        assert result.activation.status == UNCAPTURED
        assert result.activation.missing == D('14500.06')
        assert result.critical_care.status == CAPTURED
        assert any('$4,099.87' in note for note in result.notes)

    def test_99291_line_below_the_cc_price(self):
        result = run([line('0450', '4000.00', '99291')])

        assert result.activation.status == UNCAPTURED
        assert result.activation.missing == D('14500.06')
        assert result.critical_care.status == UNCAPTURED
        assert result.critical_care.missing == D('1900.13')
        assert result.missing_total == D('16400.19')

    def test_activation_alone_at_exact_price(self):
        result = run([line('0450', '14500.06')])

        assert result.activation.status == CAPTURED
        assert result.critical_care.status == UNCAPTURED
        assert result.critical_care.missing == D('5900.13')
        assert result.critical_care.basis == 'Not found'


class TestEdVisitLines:
    def test_line_at_an_ed_price_is_not_trauma(self):
        result = run([line('0450', '3200.00', '99285')])

        assert result.lines[0].read_as.startswith('ED visit 99285')
        assert result.rolled_up_total == 0
        assert result.missing_total == D('20400.19')
        assert result.notes == []

    def test_option_off_counts_it_in_the_rolled_up_total(self):
        result = run([line('0450', '3200.00', '99285')], exclude_ed_visit_lines=False)

        assert result.rolled_up_total == D('3200.00')
        assert result.missing_total == D('20400.19')


class TestCriticalCareBeyond74Minutes:
    def test_increments(self):
        assert [cc_increments(m) for m in (30, 74, 75, 104, 105, 134, 135)] == [0, 0, 1, 1, 2, 2, 3]

    def test_exact_lines(self):
        registry = Registry('Partial', 110)
        result = run(
            [line('0450', '14500.06'), line('0450', '5900.13', '99291'), line('0450', '5900.00', '99292', 2)],
            registry=registry,
        )

        assert result.critical_care.expected == D('11800.13')
        assert result.critical_care.status == CAPTURED
        assert result.missing_total == 0

    def test_99292_part_found_in_a_rolled_up_line(self):
        registry = Registry('Partial', 110)
        result = run(
            [line('0450', '14500.06'), line('0450', '5900.13', '99291'), line('0450', '6000.00')],
            registry=registry,
        )

        assert result.critical_care.status == CAPTURED
        assert result.critical_care.basis == 'Rolled-up 0450 line'


class TestRegistryDisagrees:
    def test_activation_billed_without_registry_activation(self):
        result = run([line('0450', '14500.06')], registry=Registry('', 0))

        assert result.activation.status == NOT_IN_REGISTRY
        assert result.critical_care.status == NOT_EXPECTED

    def test_level_mismatch(self):
        result = run([line('0450', '14500.06'), line('0450', '5900.13')], registry=Registry('Full', 45))

        assert result.activation.status == LEVEL_MISMATCH
        assert result.activation.missing == D('7299.94')

    def test_cc_coded_without_registry_minutes(self):
        result = run([line('0450', '20000.00', '99291')], registry=Registry('Partial', 0))

        assert result.activation.status == CAPTURED
        assert result.critical_care.status == NOT_IN_REGISTRY

    def test_zero_price_is_skipped(self):
        cdm = Cdm(activation={'Partial': D('0')}, cc_first=D('5900.13'), cc_additional=D('0'), ed_visit={})
        result = run([line('0450', '5900.13')], cdm=cdm)

        assert result.activation.status == NOT_EXPECTED
        assert result.critical_care.status == CAPTURED


class TestInputCleaning:
    def test_revenue_code_and_modifier(self):
        result = run([line('450', '18000.00', '99291-25')])

        assert result.lines[0].line.revenue_code == '0450'
        assert result.lines[0].line.hcpcs == '99291'
        assert result.critical_care.status == CAPTURED

    def test_068x_is_flagged_and_not_counted(self):
        result = run([line('0681', '14500.06')])

        assert result.lines[0].read_as.startswith('068x')
        assert result.activation.status == UNCAPTURED
        assert any('0681' in note for note in result.notes)

    def test_blank_rows_are_ignored(self):
        result = run([ClaimLine.from_raw(None, None, None, None), line('0450', '21728.88')])

        assert len(result.lines) == 1

    def test_price_collision_warning(self):
        cdm = Cdm(activation={'Partial': D('5900.13')}, cc_first=D('5900.13'), cc_additional=D('0'), ed_visit={})

        assert price_collisions(cdm) == [
            'Partial activation and 99291 have the same price ($5,900.13). A 0450 line at this price reads as Partial activation.'
        ]


class TestOptionEffects:
    def test_covered_total_uses_no_option(self):
        result = run([line('0450', '36774.79', '99291')])

        assert [effect.used for effect in result.option_effects.values()] == [False, False, False]
        assert 'covers the full expected amount' in result.option_effects['acceptance'].note

    def test_short_total_without_proof_uses_acceptance_and_shortfall(self):
        result = run([line('0450', '18000.00')])

        assert result.option_effects['acceptance'].used
        assert '88.2%' in result.option_effects['acceptance'].note
        assert result.option_effects['shortfall'].used
        assert not result.option_effects['ed_visit'].used

    def test_99291_on_the_line_makes_the_shortfall_option_unused(self):
        result = run([line('0450', '18000.00', '99291')])

        assert result.option_effects['acceptance'].used
        assert not result.option_effects['shortfall'].used
        assert '99291' in result.option_effects['shortfall'].note

    def test_within_the_acceptance_level_nothing_is_short(self):
        result = run([line('0450', '18000.00')], acceptance_pct=80)

        assert result.option_effects['acceptance'].used
        assert not result.option_effects['shortfall'].used

    def test_ed_price_line_uses_the_ed_option_either_way(self):
        excluded = run([line('0450', '3200.00', '99285')])
        counted = run([line('0450', '3200.00', '99285')], exclude_ed_visit_lines=False)

        assert excluded.option_effects['ed_visit'].used
        assert counted.option_effects['ed_visit'].used
        assert counted.lines[0].read_as == 'At the 99285 ED visit price: counted in the 0450 total (rule option)'
