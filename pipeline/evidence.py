"""Conservative decisions for publication gaps and matching source claims."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import re

DIMENSIONS = ('period', 'span', 'measure', 'scope', 'unit', 'basis', 'definition')


def gap(expected: bool, observed: bool, notice: bool = False, published: bool = False,
        failed: bool = False, omitted: bool = False) -> str:
    """A missed deadline by itself never proves the producer stopped publication."""
    if observed:
        return 'present'
    if not expected:
        return 'not_due'
    if notice:
        return 'suspended'
    if omitted:
        return 'omitted'
    if published:
        return 'collection_gap'
    return 'check_failed' if failed else 'unconfirmed'


def classify(left: dict, right: dict) -> str:
    """Classify a pair of attributed observations. Review is never a public verdict."""
    for claim in (left, right):
        if any(not str(claim.get(key) or '').strip() for key in (*DIMENSIONS, 'origin', 'date', 'value')):
            return 'unknown'
        if not isinstance(claim['span'], int) or isinstance(claim['span'], bool) or claim['span'] < 1:
            return 'unknown'
        try:
            date.fromisoformat(claim['date'])
        except (ValueError, TypeError):
            return 'unknown'
        if not isinstance(claim['value'], str) or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)', claim['value']):
            return 'unknown'
    if any(left[k] != right[k] for k in DIMENSIONS):
        return 'incomparable'
    a, b = Decimal(left['value']), Decimal(right['value'])
    if left['origin'] == right['origin']:
        if left['date'] == right['date'] and a == b:
            return 'duplicate'
        if left['date'] != right['date'] and a != b:
            return 'revision'
    if a == b:
        return 'agreement'
    # Only use this test on measures rounded to the nearest printed unit.
    half_widths = (Decimal(1).scaleb(x.as_tuple().exponent) / 2 for x in (a, b))
    return 'rounding' if abs(a - b) <= sum(half_widths) else 'review'
