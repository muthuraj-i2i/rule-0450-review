"""The 0450 rule for trauma arrivals without prenotification (the "80/20" rule).

An arrival without prenotification bills every trauma charge under revenue
code 0450. A hospital can roll the activation, critical care and other ED
charges into one 0450 line, so the 837I does not always show each service on
its own line. This module reads the 0450 lines against the client's CDM and
the registry, and decides for activation and for critical care whether the
claim captured it.

Pure Python, no UI: the Streamlit pages call ``evaluate``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from dataclasses import field
from decimal import ROUND_HALF_UP
from decimal import Decimal
from decimal import InvalidOperation
from typing import Any

ZERO = Decimal('0.00')
CENT = Decimal('0.01')

LEVELS = ('Full', 'Partial', 'Evaluation')
ED_VISIT_CODES = ('99281', '99282', '99283', '99284', '99285')
CC_FIRST_CODE = '99291'
CC_ADDITIONAL_CODE = '99292'
CC_CODES = (CC_FIRST_CODE, CC_ADDITIONAL_CODE)
REVENUE_CODE_0450 = '0450'
PRENOTIFICATION_PREFIX = '068'
MAX_CC_INCREMENTS = 999

# Finding statuses, as the reviewer sees them.
CAPTURED = 'Captured'
UNCAPTURED = 'Uncaptured'
LEVEL_MISMATCH = 'Captured at a different level'
NOT_IN_REGISTRY = 'Billed, not in registry'
NOT_EXPECTED = 'Not expected'

# Where a shortfall goes when the claim does not show which service is short.
SHORTFALL_TO_CC = 'cc'
SHORTFALL_TO_ACTIVATION = 'activation'
SHORTFALL_COMBINED = 'combined'

ACTIVATION = 'activation'
CRITICAL_CARE = 'cc'

# The rule options, as keys of Evaluation.option_effects.
ACCEPTANCE_OPTION = 'acceptance'
SHORTFALL_OPTION = 'shortfall'
ED_VISIT_OPTION = 'ed_visit'


# --------------------------------------------------------------------------- #
# Input cleaning                                                              #
# --------------------------------------------------------------------------- #


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return str(value).strip() == ''


def money(value: Any) -> Decimal:
    """A currency amount rounded to the cent. Blank or unreadable input is $0.00."""
    if _is_blank(value):
        return ZERO
    try:
        amount = Decimal(str(value).replace(',', '').replace('$', '').strip())
    except InvalidOperation:
        return ZERO
    if not amount.is_finite():
        return ZERO
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(amount: Decimal) -> str:
    sign = '-' if amount < 0 else ''
    return f'{sign}${abs(amount):,.2f}'


def normalize_revenue_code(value: Any) -> str:
    """'450' and '0450' are the same revenue code."""
    if _is_blank(value):
        return ''
    code = str(value).strip()
    if code.endswith('.0'):  # a number typed into a spreadsheet cell
        code = code[:-2]
    if code.isdigit() and len(code) < 4:
        code = code.zfill(4)
    return code


def normalize_hcpcs(value: Any) -> str:
    """The base code, without modifiers: '99291-25' and '99291 25' read as '99291'."""
    if _is_blank(value):
        return ''
    code = str(value).strip().upper()
    if code.endswith('.0'):
        code = code[:-2]
    for separator in ('-', ' ', ':'):
        code = code.split(separator)[0]
    return code


def normalize_units(value: Any) -> int:
    """Units default to 1 when blank or zero."""
    units = money(value)
    return int(units) if units >= 1 else 1


# --------------------------------------------------------------------------- #
# Inputs                                                                      #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Cdm:
    """The client's 0450 prices, as of the date of service."""

    activation: dict[str, Decimal]  # level -> price
    cc_first: Decimal  # 99291, the first 30-74 minutes
    cc_additional: Decimal  # 99292, each 30 minutes beyond 74
    ed_visit: dict[str, Decimal]  # 99281..99285 -> price

    def activation_price(self, level: str) -> Decimal:
        return self.activation.get(level, ZERO)


@dataclass(frozen=True)
class Registry:
    activation_level: str = ''  # '' means no activation
    cc_minutes: int = 0


@dataclass(frozen=True)
class ClaimLine:
    revenue_code: str
    hcpcs: str
    units: int
    amount: Decimal

    @classmethod
    def from_raw(cls, revenue_code: Any, hcpcs: Any, units: Any, amount: Any) -> ClaimLine:
        return cls(
            revenue_code=normalize_revenue_code(revenue_code),
            hcpcs=normalize_hcpcs(hcpcs),
            units=normalize_units(units),
            amount=money(amount),
        )

    @property
    def is_empty(self) -> bool:
        return not self.revenue_code and not self.hcpcs and self.amount == 0


@dataclass(frozen=True)
class RuleOptions:
    # A rolled-up 0450 total at or above this percentage of the expected amount counts as captured.
    acceptance_pct: int = 100
    # Where a shortfall goes when no line shows which service is short.
    shortfall_to: str = SHORTFALL_TO_CC
    # Read a 0450 line at exactly an ED visit price as an ED visit, not as trauma.
    exclude_ed_visit_lines: bool = True


# --------------------------------------------------------------------------- #
# Outputs                                                                     #
# --------------------------------------------------------------------------- #


@dataclass
class LineReading:
    line: ClaimLine
    read_as: str
    in_rolled_up_total: bool = False


@dataclass
class ServiceFinding:
    service: str
    status: str
    expected: Decimal
    missing: Decimal = ZERO
    shared_shortfall: bool = False
    basis: str = ''
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class OptionEffect:
    """Whether a rule option took part in this finding, and why or why not."""

    used: bool
    note: str


@dataclass
class Evaluation:
    activation: ServiceFinding
    critical_care: ServiceFinding
    lines: list[LineReading]
    expected_total: Decimal
    billed_0450_total: Decimal
    rolled_up_total: Decimal
    missing_total: Decimal
    notes: list[str]
    option_effects: dict[str, OptionEffect]


@dataclass(frozen=True)
class Expected:
    activation: Decimal
    cc_first: Decimal
    cc_additional_units: int
    cc_additional: Decimal

    @property
    def cc(self) -> Decimal:
        return self.cc_first + self.cc_additional

    @property
    def total(self) -> Decimal:
        return self.activation + self.cc


# --------------------------------------------------------------------------- #
# Expected charges                                                            #
# --------------------------------------------------------------------------- #


def cc_increments(minutes: int) -> int:
    """99292 units: one for each started 30 minutes beyond 74 (75-104 = 1, 105-134 = 2)."""
    if minutes <= 74:
        return 0
    return min(math.ceil((minutes - 74) / 30), MAX_CC_INCREMENTS)


def expected_charges(registry: Registry, cdm: Cdm) -> Expected:
    activation = cdm.activation_price(registry.activation_level) if registry.activation_level else ZERO
    has_cc = registry.cc_minutes >= 30
    cc_first = cdm.cc_first if has_cc else ZERO
    units = cc_increments(registry.cc_minutes) if has_cc else 0
    cc_additional = cdm.cc_additional * units if units and cdm.cc_additional > 0 else ZERO
    return Expected(
        activation=activation,
        cc_first=cc_first,
        cc_additional_units=units if cc_additional > 0 else 0,
        cc_additional=cc_additional,
    )


def describe_expected(expected: Expected, registry: Registry) -> list[str]:
    parts = []
    if expected.activation > 0:
        parts.append(f'{registry.activation_level} activation {fmt(expected.activation)}')
    if expected.cc_first > 0:
        parts.append(f'99291 {fmt(expected.cc_first)}')
    if expected.cc_additional > 0:
        parts.append(f'99292 × {expected.cc_additional_units} {fmt(expected.cc_additional)}')
    return parts


def price_collisions(cdm: Cdm) -> list[str]:
    """Prices that the rule cannot tell apart. The first name in each group wins."""
    named: list[tuple[str, Decimal]] = [(f'{level} activation', cdm.activation_price(level)) for level in LEVELS]
    named += [('99291', cdm.cc_first), ('99292', cdm.cc_additional)]
    named += [(code, cdm.ed_visit.get(code, ZERO)) for code in ED_VISIT_CODES]

    groups: dict[Decimal, list[str]] = {}
    for name, price in named:
        if price > 0:
            groups.setdefault(price, []).append(name)

    return [
        f'{" and ".join(names)} have the same price ({fmt(price)}). A 0450 line at this price reads as {names[0]}.'
        for price, names in groups.items()
        if len(names) > 1
    ]


# --------------------------------------------------------------------------- #
# The rule                                                                    #
# --------------------------------------------------------------------------- #


def _activation_level_for(amount: Decimal, cdm: Cdm) -> str:
    for level in LEVELS:
        price = cdm.activation_price(level)
        if price > 0 and amount == price:
            return level
    return ''


def _ed_visit_code_for(line: ClaimLine, cdm: Cdm) -> str:
    candidates = (line.hcpcs,) if line.hcpcs in ED_VISIT_CODES else ED_VISIT_CODES if not line.hcpcs else ()
    for code in candidates:
        price = cdm.ed_visit.get(code, ZERO)
        if price > 0 and line.amount == price:
            return code
    return ''


@dataclass
class _ExactMatches:
    activation: tuple[ClaimLine, str] | None = None  # (line, level)
    cc_first: ClaimLine | None = None
    cc_additional: ClaimLine | None = None
    rolled_up: list[ClaimLine] = field(default_factory=list)
    ed_price_lines: int = 0


def _read_lines(lines: list[ClaimLine], cdm: Cdm, options: RuleOptions) -> tuple[_ExactMatches, list[LineReading], list[str]]:
    """Step 1: exact matches first. Every other 0450 line goes into the rolled-up total."""
    found = _ExactMatches()
    readings: list[LineReading] = []
    notes: list[str] = []

    for line in lines:
        if line.is_empty:
            continue
        code = line.revenue_code

        if code.startswith(PRENOTIFICATION_PREFIX):
            readings.append(LineReading(line, '068x is not allowed for an arrival without prenotification. Not counted.'))
            notes.append(
                f'Revenue code {code} is billed. An arrival without prenotification must bill trauma under 0450, never 068x.'
            )
            continue
        if code != REVENUE_CODE_0450:
            readings.append(LineReading(line, 'Not revenue code 0450. Not considered.'))
            continue
        if line.amount <= 0:
            readings.append(LineReading(line, '0450 with no charge. Not considered.'))
            continue

        if not line.hcpcs and found.activation is None:
            level = _activation_level_for(line.amount, cdm)
            if level:
                found.activation = (line, level)
                readings.append(LineReading(line, f'Activation: exact match to the {level} price'))
                continue

        if line.hcpcs in ('', CC_FIRST_CODE) and found.cc_first is None and cdm.cc_first > 0 and line.amount == cdm.cc_first:
            found.cc_first = line
            readings.append(LineReading(line, 'Critical care 99291: exact match to the CDM price'))
            continue

        if (
            line.hcpcs in ('', CC_ADDITIONAL_CODE)
            and found.cc_additional is None
            and cdm.cc_additional > 0
            and line.amount == cdm.cc_additional * line.units
        ):
            found.cc_additional = line
            readings.append(LineReading(line, f'Critical care 99292 × {line.units}: exact match to the CDM price'))
            continue

        ed_code = _ed_visit_code_for(line, cdm)
        if ed_code:
            found.ed_price_lines += 1
            if options.exclude_ed_visit_lines:
                readings.append(LineReading(line, f'ED visit {ed_code}: exact match to the CDM price. Not trauma.'))
                continue
            found.rolled_up.append(line)
            readings.append(
                LineReading(line, f'At the {ed_code} ED visit price: counted in the 0450 total (rule option)', in_rolled_up_total=True)
            )
            continue

        found.rolled_up.append(line)
        readings.append(LineReading(line, 'Rolled-up 0450: counted in the 0450 total', in_rolled_up_total=True))

    return found, readings, notes


def _activation_from_exact(
    registry: Registry, expected: Expected, found: _ExactMatches, finding: ServiceFinding
) -> Decimal:
    """Step 2 for activation. Returns the amount still to find in the rolled-up total."""
    level = registry.activation_level

    if expected.activation == 0:
        if found.activation:
            line, billed_level = found.activation
            finding.status = NOT_IN_REGISTRY
            finding.basis = 'Exact match'
            finding.reasons.append(
                f'A 0450 line is billed at exactly the {billed_level} activation price ({fmt(line.amount)}), '
                'but the registry shows no activation.'
            )
        elif level:
            finding.status = NOT_EXPECTED
            finding.reasons.append(
                f'The registry level is {level}, but its CDM price is $0.00. '
                'A $0 price means the client does not bill this service, so the rule skips it.'
            )
        else:
            finding.status = NOT_EXPECTED
            finding.reasons.append('The registry shows no trauma activation.')
        return ZERO

    if found.activation is None:
        return expected.activation

    line, billed_level = found.activation
    finding.basis = 'Exact match'
    if billed_level == level:
        finding.status = CAPTURED
        finding.reasons.append(
            f'A 0450 line with no HCPCS is billed at exactly the {level} activation price ({fmt(line.amount)}).'
        )
        return ZERO

    difference = expected.activation - line.amount
    finding.status = LEVEL_MISMATCH
    finding.missing = max(difference, ZERO)
    finding.reasons.append(
        f'A 0450 line is billed at the {billed_level} price ({fmt(line.amount)}), '
        f'but the registry level is {level} ({fmt(expected.activation)}).'
    )
    if difference > 0:
        finding.reasons.append(f'The billed level is lower than the registry level. Missing: {fmt(difference)}.')
    else:
        finding.reasons.append(f'The billed level is higher than the registry level by {fmt(-difference)}.')
    return ZERO


def _cc_from_exact(
    registry: Registry, expected: Expected, cdm: Cdm, found: _ExactMatches, finding: ServiceFinding
) -> tuple[Decimal, str]:
    """Step 2 for critical care. Returns (amount still to find, label for it)."""
    minutes = registry.cc_minutes

    if expected.cc == 0:
        if found.cc_first or found.cc_additional:
            finding.status = NOT_IN_REGISTRY
            finding.basis = 'Exact match'
            finding.reasons.append(
                f'A 0450 line is billed at exactly a critical care price, but the registry shows {minutes} minutes. '
                'Critical care is billed from 30 minutes.'
            )
        elif minutes >= 30:
            finding.status = NOT_EXPECTED
            finding.reasons.append(
                f'The registry shows {minutes} minutes, but the CDM price for 99291 is $0.00. '
                'A $0 price means the client does not bill this service, so the rule skips it.'
            )
        else:
            finding.status = NOT_EXPECTED
            finding.reasons.append(
                f'The registry shows {minutes} minutes of critical care. Critical care is billed from 30 minutes.'
            )
        return ZERO, ''

    covered = ZERO
    if expected.cc_first > 0 and found.cc_first:
        covered += expected.cc_first
        finding.reasons.append(f'99291: a 0450 line is billed at exactly the CDM price ({fmt(found.cc_first.amount)}).')

    if found.cc_additional:
        billed_units = found.cc_additional.units
        needed_units = expected.cc_additional_units
        if needed_units:
            used = min(billed_units, needed_units)
            covered += cdm.cc_additional * used
            finding.reasons.append(
                f'99292: a 0450 line is billed at exactly {billed_units} × the CDM price ({fmt(found.cc_additional.amount)}).'
            )
        if billed_units > needed_units:
            finding.reasons.append(
                f'99292 is billed for {billed_units} unit(s), but {minutes} registry minutes support {needed_units}.'
            )

    remaining = expected.cc - covered
    if remaining == 0:
        finding.status = CAPTURED
        finding.basis = 'Exact match'
        return ZERO, ''

    label = 'critical care' if covered == 0 else 'the rest of critical care'
    return remaining, label


def evaluate(registry: Registry, lines: list[ClaimLine], cdm: Cdm, options: RuleOptions | None = None) -> Evaluation:
    options = options or RuleOptions()
    expected = expected_charges(registry, cdm)
    found, readings, notes = _read_lines(lines, cdm, options)

    activation = ServiceFinding('Trauma activation', status='', expected=expected.activation)
    critical_care = ServiceFinding('Critical care', status='', expected=expected.cc)
    findings = {ACTIVATION: activation, CRITICAL_CARE: critical_care}

    # Step 2: what the exact matches explain.
    pending: dict[str, Decimal] = {}
    labels = {ACTIVATION: 'activation', CRITICAL_CARE: 'critical care'}
    activation_left = _activation_from_exact(registry, expected, found, activation)
    if activation_left > 0:
        pending[ACTIVATION] = activation_left
    cc_left, cc_label = _cc_from_exact(registry, expected, cdm, found, critical_care)
    if cc_left > 0:
        pending[CRITICAL_CARE] = cc_left
        labels[CRITICAL_CARE] = cc_label

    # Step 3: the rolled-up 0450 total.
    pool = sum((line.amount for line in found.rolled_up), ZERO)
    cc_coded = any(line.hcpcs in CC_CODES for line in found.rolled_up)

    if cc_coded and expected.cc == 0 and critical_care.status == NOT_EXPECTED:
        critical_care.status = NOT_IN_REGISTRY
        critical_care.basis = 'Rolled-up 0450 line'
        critical_care.reasons.append('A rolled-up 0450 line carries 99291 or 99292, so critical care is billed.')

    effects = {
        ACCEPTANCE_OPTION: OptionEffect(False, 'Not used in this scenario: no service is read from a rolled-up 0450 total.'),
        SHORTFALL_OPTION: OptionEffect(False, 'Not used in this scenario: no rolled-up 0450 total is short.'),
        ED_VISIT_OPTION: _ed_visit_effect(found.ed_price_lines, options),
    }
    shared_shortfall = _apply_rolled_up(pending, labels, findings, pool, cc_coded, options, effects)

    unused = _unused_pool(findings, pending, pool)
    if unused > 0:
        notes.append(
            f'{fmt(unused)} of the rolled-up 0450 total is not needed for the registry services. '
            'The rule reads it as other ED charges.'
        )

    missing_total = sum((f.missing for f in findings.values() if not f.shared_shortfall), ZERO) + shared_shortfall
    billed_0450 = sum(
        (r.line.amount for r in readings if r.line.revenue_code == REVENUE_CODE_0450 and r.line.amount > 0), ZERO
    )

    return Evaluation(
        activation=activation,
        critical_care=critical_care,
        lines=readings,
        expected_total=expected.total,
        billed_0450_total=billed_0450,
        rolled_up_total=pool,
        missing_total=missing_total,
        notes=notes,
        option_effects=effects,
    )


def _ed_visit_effect(ed_price_lines: int, options: RuleOptions) -> OptionEffect:
    if not ed_price_lines:
        return OptionEffect(False, 'Not used in this scenario: no 0450 line is at exactly an ED visit price.')
    lines = '1 line is' if ed_price_lines == 1 else f'{ed_price_lines} lines are'
    if options.exclude_ed_visit_lines:
        return OptionEffect(True, f'Used: {lines} at an ED visit price and read as an ED visit.')
    return OptionEffect(True, f'Used: {lines} at an ED visit price and counted in the 0450 total.')


def _apply_rolled_up(
    pending: dict[str, Decimal],
    labels: dict[str, str],
    findings: dict[str, ServiceFinding],
    pool: Decimal,
    cc_coded: bool,
    options: RuleOptions,
    effects: dict[str, OptionEffect],
) -> Decimal:
    """Decide the services that exact matches did not explain. Returns a shared shortfall, if any.

    Records in ``effects`` whether the acceptance level and the shortfall option took part.
    """
    if not pending:
        return ZERO

    # A service that costs more than the whole rolled-up total cannot be inside it.
    # A line coded 99291/99292 proves critical care is billed, so it is never ruled out.
    for key in list(pending):
        if key == CRITICAL_CARE and cc_coded:
            continue
        if pending[key] > pool:
            finding = findings[key]
            finding.status = UNCAPTURED
            finding.missing = pending[key]
            finding.basis = 'Not found'
            if pool == 0:
                finding.reasons.append(
                    f'No 0450 line matches the {labels[key]} price ({fmt(pending[key])}), '
                    'and no other 0450 charge is left that could hold it.'
                )
            else:
                finding.reasons.append(
                    f'The rolled-up 0450 total ({fmt(pool)}) is less than the {labels[key]} charge '
                    f'({fmt(pending[key])}), so the {labels[key]} cannot be inside it.'
                )
            del pending[key]

    if not pending:
        return ZERO

    need = sum(pending.values(), ZERO)
    threshold = (need * Decimal(options.acceptance_pct) / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    parts = ' + '.join(f'{labels[key]} {fmt(amount)}' for key, amount in pending.items())

    if pool >= need:
        effects[ACCEPTANCE_OPTION] = OptionEffect(
            False, 'Not used in this scenario: the rolled-up 0450 total covers the full expected amount.'
        )
    else:
        pct = (pool / need * 100).quantize(Decimal('0.1'))
        effects[ACCEPTANCE_OPTION] = OptionEffect(True, f'Used: the rolled-up 0450 total is {pct}% of the expected amount.')

    if pool >= threshold:
        if pool >= need:
            reasons = [
                f'The rolled-up 0450 total ({fmt(pool)}) is equal to or more than the expected {fmt(need)} ({parts}).'
            ]
            if pool > need:
                reasons.append(f'The extra {fmt(pool - need)} is accepted as other ED charges in the same line.')
        else:
            pct = (pool / need * 100).quantize(Decimal('0.1'))
            reasons = [
                f'The rolled-up 0450 total ({fmt(pool)}) is {pct}% of the expected {fmt(need)} ({parts}). '
                f'That is within the {options.acceptance_pct}% acceptance level.'
            ]
        for key in pending:
            finding = findings[key]
            finding.status = CAPTURED
            finding.basis = 'Rolled-up 0450 line'
            if key == CRITICAL_CARE and cc_coded:
                finding.reasons.append('A rolled-up 0450 line carries 99291 or 99292.')
            finding.reasons.extend(reasons)
        return ZERO

    shortfall = need - pool

    if len(pending) == 1:
        effects[SHORTFALL_OPTION] = OptionEffect(
            False, f'Not used in this scenario: only {labels[next(iter(pending))]} is read from the 0450 total.'
        )
        key = next(iter(pending))
        finding = findings[key]
        finding.status = UNCAPTURED
        finding.missing = shortfall
        finding.basis = 'Rolled-up 0450 line, short'
        if key == CRITICAL_CARE and cc_coded:
            finding.reasons.append('A rolled-up 0450 line carries 99291 or 99292, so critical care is billed.')
        finding.reasons.append(
            f'The rolled-up 0450 total ({fmt(pool)}) is less than the expected {labels[key]} charge '
            f'({fmt(need)}). Missing: {fmt(shortfall)}.'
        )
        return ZERO

    intro = f'The rolled-up 0450 total ({fmt(pool)}) is less than the expected {fmt(need)} ({parts}) by {fmt(shortfall)}.'

    if cc_coded:
        effects[SHORTFALL_OPTION] = OptionEffect(
            False, 'Not used in this scenario: a line carries 99291 or 99292, so the shortfall is on activation.'
        )
    else:
        effects[SHORTFALL_OPTION] = OptionEffect(True, 'Used: the claim does not show which service is short.')

    if options.shortfall_to == SHORTFALL_COMBINED and not cc_coded:
        for key in pending:
            finding = findings[key]
            finding.status = UNCAPTURED
            finding.missing = shortfall
            finding.shared_shortfall = True
            finding.basis = 'Rolled-up 0450 line, short'
            finding.reasons.extend(
                [intro, 'The claim does not show which service is short, so activation and critical care share the shortfall.']
            )
        return shortfall

    if cc_coded:
        order = [CRITICAL_CARE, ACTIVATION]
        why = 'A rolled-up 0450 line carries 99291 or 99292, so critical care is in the line. The rest of the total is read as activation.'
    elif options.shortfall_to == SHORTFALL_TO_ACTIVATION:
        order = [CRITICAL_CARE, ACTIVATION]
        why = 'The claim does not show which service is short. Rule option: critical care is read first, so the shortfall is on activation.'
    else:
        order = [ACTIVATION, CRITICAL_CARE]
        why = 'The claim does not show which service is short. Rule option: activation is read first, so the shortfall is on critical care.'

    remaining = pool
    for key in order:
        finding = findings[key]
        cover = min(remaining, pending[key])
        remaining -= cover
        missing = pending[key] - cover
        finding.status = CAPTURED if missing == 0 else UNCAPTURED
        finding.missing = missing
        finding.basis = 'Rolled-up 0450 line' if missing == 0 else 'Rolled-up 0450 line, short'
        finding.reasons.extend([intro, why])
        if missing == 0:
            finding.reasons.append(f'The {labels[key]} charge ({fmt(pending[key])}) is covered.')
        else:
            finding.reasons.append(
                f'{fmt(cover)} of the {labels[key]} charge ({fmt(pending[key])}) is covered. Missing: {fmt(missing)}.'
            )
    return ZERO


def _unused_pool(findings: dict[str, ServiceFinding], pending: dict[str, Decimal], pool: Decimal) -> Decimal:
    """The part of the rolled-up total that no service took.

    ``pending`` holds, after ``_apply_rolled_up``, only the services that the
    rolled-up total was read against, with the amount each needed from it.
    """
    if pool == 0 or any(f.shared_shortfall for f in findings.values()):
        return ZERO
    taken = sum((pending[key] - findings[key].missing for key in pending), ZERO)
    return max(pool - taken, ZERO)
