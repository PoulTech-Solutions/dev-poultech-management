"""Bill-book line amount. Eggs convert by tray and box. Other kinds stay on one unit."""

from __future__ import annotations

from decimal import Decimal

EGGS_PER_TRAY = 30
TRAYS_PER_BOX = 10
EGGS_PER_BOX = EGGS_PER_TRAY * TRAYS_PER_BOX

_KINDS = frozenset({'eggs', 'litter', 'culls', 'gunny'})

# Eggs covered by one rate unit, or by one quantity unit.
_EGG_RATE = {'per_egg': 1, 'per_tray': EGGS_PER_TRAY, 'per_100_eggs': 100}
_EGG_QTY = {'eggs': 1, 'tray': EGGS_PER_TRAY, 'box': EGGS_PER_BOX}
# Every egg rate can use eggs, trays, or boxes. A tray is 30 eggs and a box is 300.
_EGG_QTY_FOR_RATE = {
    'per_egg': frozenset({'eggs', 'tray', 'box'}),
    'per_tray': frozenset({'eggs', 'tray', 'box'}),
    'per_100_eggs': frozenset({'eggs', 'tray', 'box'}),
}

# Rate unit -> the only quantity unit that matches it.
_MATCHED: dict[str, dict[str, str]] = {
    'litter': {
        'per_sqft': 'sq_feet',
        'brass': 'brass',
        'per_bag': 'bag',
        'line': 'line',
    },
    'culls': {'per_bird': 'birds', 'per_kg': 'kg'},
    'gunny': {'per_bag': 'bags', 'per_kg': 'kg'},
}

_ALIAS = {
    'per egg': 'per_egg',
    'per tray': 'per_tray',
    'per 100 eggs': 'per_100_eggs',
    'per 100': 'per_100_eggs',
    'eggs': 'eggs',
    'egg': 'eggs',
    'tray': 'tray',
    'box': 'box',
    'box (10 tray)': 'box',
    'box (10 trays)': 'box',
    'per sq.ft': 'per_sqft',
    'per sq ft': 'per_sqft',
    'per sqft': 'per_sqft',
    'sq. feet': 'sq_feet',
    'sq feet': 'sq_feet',
    'square feet': 'sq_feet',
    'brass tally': 'brass',
    'brass': 'brass',
    'per bag': 'per_bag',
    'bag': 'bag',
    'bags': 'bags',
    'line': 'line',
    'per bird': 'per_bird',
    'birds': 'birds',
    'bird': 'birds',
    'per kg': 'per_kg',
    'kg': 'kg',
}


def canonical_unit(value: str) -> str:
    key = ' '.join(value.strip().lower().replace('_', ' ').split())
    return _ALIAS.get(key, key.replace(' ', '_'))


def compute_bill_amount(
    *,
    kind: str,
    quantity: Decimal,
    rate: Decimal,
    rate_unit: str,
    qty_unit: str,
) -> Decimal:
    """Payable in rupees, quantized to paise. Raises ValueError when the pair is not allowed."""
    bill_kind = kind.strip().lower()
    if bill_kind not in _KINDS:
        raise ValueError('bill_kind must be eggs, litter, culls, or gunny')
    if quantity <= 0 or rate <= 0:
        raise ValueError('Quantity and rate must be greater than zero')

    rate_key = canonical_unit(rate_unit)
    qty_key = canonical_unit(qty_unit)

    if bill_kind == 'eggs':
        allowed = _EGG_QTY_FOR_RATE.get(rate_key)
        if allowed is None or qty_key not in allowed:
            raise ValueError('This quantity does not match the egg rate')
        eggs_in_rate = Decimal(_EGG_RATE[rate_key])
        eggs_in_qty = Decimal(_EGG_QTY[qty_key])
        amount = rate * quantity * eggs_in_qty / eggs_in_rate
    else:
        expected = _MATCHED[bill_kind].get(rate_key)
        if expected is None or qty_key != expected:
            raise ValueError('Quantity unit must match the selected rate')
        amount = rate * quantity

    money = amount.quantize(Decimal('0.01'))
    if money <= 0:
        raise ValueError('Amount must be greater than zero')
    return money


def infer_bill_kind_from_sale(*, bill_kind: str | None, qty_unit: str, item: str | None) -> str:
    """Guess stock kind for legacy rows missing bill_kind."""
    kind = (bill_kind or '').strip().lower()
    if kind in _KINDS:
        return kind
    qty_key = canonical_unit(qty_unit)
    if qty_key in _EGG_QTY:
        return 'eggs'
    if qty_key == 'birds' and 'cull' in (item or '').lower():
        return 'culls'
    return ''


def quantity_to_stock_units(*, kind: str, quantity: Decimal, qty_unit: str) -> int:
    """Eggs or cull birds consumed from sellable stock for one bill line."""
    bill_kind = kind.strip().lower()
    qty_key = canonical_unit(qty_unit)
    if bill_kind == 'eggs':
        if qty_key not in _EGG_QTY:
            raise ValueError('Invalid egg quantity unit')
        eggs = quantity * Decimal(_EGG_QTY[qty_key])
        return int(eggs.to_integral_value())
    if bill_kind == 'culls':
        if qty_key not in ('birds', 'kg'):
            raise ValueError('Invalid culls quantity unit')
        if qty_key == 'kg':
            raise ValueError('Culls stock is tracked in birds; use per_bird billing for now')
        return int(quantity.to_integral_value())
    return 0
