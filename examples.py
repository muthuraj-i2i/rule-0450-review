"""Ready-made scenarios for the review.

Examples that need an exact CDM price read it from the current CDM, so they
still show the same case after the client enters their own prices. The others
use fixed amounts that were chosen for the sample prices.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rule_engine import Cdm

Row = dict[str, object]


def row(amount: object, hcpcs: str = '', units: int = 1) -> Row:
    """One 0450 line."""
    return {'hcpcs': hcpcs, 'units': units, 'amount': float(amount)}


@dataclass(frozen=True)
class Example:
    name: str
    description: str
    activation_level: str
    cc_minutes: int
    lines: Callable[[Cdm], list[Row]]


def _partial(cdm: Cdm) -> float:
    return float(cdm.activation_price('Partial'))


EXAMPLES: list[Example] = [
    Example(
        name='Client claim: rolled-up 0450 with 99291 ($36,774.79)',
        description=(
            'The 0450 line of the claim the client shared. The other lines on that claim are not 0450, '
            'so the rule does not read them. The registry values are assumed: Partial activation and '
            '45 minutes of critical care.'
        ),
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row('36774.79', '99291')],
    ),
    Example(
        name='Client rule example: one 0450 line, no HCPCS ($21,728.88)',
        description="From the client's rule: Partial activation and critical care, billed as one 0450 line.",
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row('21728.88')],
    ),
    Example(
        name='Separate 0450 lines at the exact CDM prices',
        description='Activation and critical care each on their own line. No rolled-up line.',
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row(_partial(cdm)), row(cdm.cc_first, '99291')],
    ),
    Example(
        name='Activation billed alone, critical care not billed',
        description='One 0450 line at exactly the Partial price. The registry also shows critical care.',
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row(_partial(cdm))],
    ),
    Example(
        name='Rolled-up 0450 below the expected amount, no HCPCS ($18,000)',
        description='The claim does not show which service is short. The rule options decide where the shortfall goes. Built for the sample prices.',
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row('18000.00')],
    ),
    Example(
        name='Rolled-up 0450 below the expected amount, with 99291 ($18,000)',
        description='99291 on the line shows that critical care is in it, so the shortfall is on activation. Built for the sample prices.',
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row('18000.00', '99291')],
    ),
    Example(
        name='0450 below both trauma prices ($3,000)',
        description='The line is too small to hold activation or critical care, so it is read as other ED charges. Built for the sample prices.',
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row('3000.00')],
    ),
    Example(
        name='ED visit at the 99285 price',
        description='A 0450 line at exactly an ED visit price is an ED visit, not trauma.',
        activation_level='Partial',
        cc_minutes=45,
        lines=lambda cdm: [row(cdm.ed_visit.get('99285', 0), '99285')],
    ),
    Example(
        name='Critical care beyond 74 minutes (110 minutes)',
        description='110 minutes = 99291 + 99292 × 2. Each service on its own line at the exact price.',
        activation_level='Partial',
        cc_minutes=110,
        lines=lambda cdm: [
            row(_partial(cdm)),
            row(cdm.cc_first, '99291'),
            row(cdm.cc_additional * 2, '99292', 2),
        ],
    ),
    Example(
        name='Activation billed, but no activation in the registry',
        description='A 0450 line at exactly the Partial price while the registry shows no activation.',
        activation_level='',
        cc_minutes=0,
        lines=lambda cdm: [row(_partial(cdm))],
    ),
]
