"""Feed formulation & feed cost maths (pure, no DB).

Sheet per shed (matches the notebook page):
    Raw materials:  value = quantity (kg) x rate (Rs/kg)
    Medicines:      value = quantity (gm) / 1000 x rate (Rs/kg)

    A = raw kg        C = raw value
    B = medicine kg   D = medicine value
    Total kg = A + B        Total payment = C + D
    Feed cost per kg = (C + D) / (A + B)

Daily feed investment (Rs) = feed cost per kg x that day's feed (kg) from the record book.
A formula applies from its ``effective_from`` date until the next formula's date.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

MONEY = Decimal('0.01')
KG = Decimal('0.001')
RATE = Decimal('0.0001')
GRAMS_PER_KG = Decimal('1000')


def _dec(value: Any) -> Decimal:
    if value is None or value == '':
        return Decimal('0')
    return value if isinstance(value, Decimal) else Decimal(str(value))


@dataclass(frozen=True)
class SheetLine:
    name: str
    quantity: Decimal  # kg for raw materials, gm for medicines
    rate_inr: Decimal  # Rs per kg
    value_inr: Decimal

    def as_json(self) -> dict[str, str]:
        return {
            'name': self.name,
            'quantity': str(self.quantity),
            'rate_inr': str(self.rate_inr),
            'value_inr': str(self.value_inr),
        }


@dataclass(frozen=True)
class FormulaTotals:
    raw_lines: tuple[SheetLine, ...]
    medicine_lines: tuple[SheetLine, ...]
    raw_kg: Decimal  # A
    medicine_kg: Decimal  # B
    raw_value_inr: Decimal  # C
    medicine_value_inr: Decimal  # D
    total_kg: Decimal  # A + B
    total_value_inr: Decimal  # C + D
    rate_per_kg_inr: Decimal  # (C + D) / (A + B)


def _lines(items: Iterable[Mapping[str, Any]], *, grams: bool) -> list[SheetLine]:
    out: list[SheetLine] = []
    for item in items:
        qty = _dec(item.get('quantity')).quantize(KG, ROUND_HALF_UP)
        if qty <= 0:
            continue
        rate = _dec(item.get('rate_inr')).quantize(MONEY, ROUND_HALF_UP)
        kg = qty / GRAMS_PER_KG if grams else qty
        out.append(
            SheetLine(
                name=str(item.get('name') or '').strip(),
                quantity=qty,
                rate_inr=rate,
                value_inr=(kg * rate).quantize(MONEY, ROUND_HALF_UP),
            )
        )
    return out


def compute_formula(
    raw_items: Iterable[Mapping[str, Any]], medicine_items: Iterable[Mapping[str, Any]] = ()
) -> FormulaTotals:
    raw = _lines(raw_items, grams=False)
    meds = _lines(medicine_items, grams=True)
    raw_kg = sum((line.quantity for line in raw), Decimal('0'))
    med_kg = (sum((line.quantity for line in meds), Decimal('0')) / GRAMS_PER_KG).quantize(KG, ROUND_HALF_UP)
    raw_value = sum((line.value_inr for line in raw), Decimal('0'))
    med_value = sum((line.value_inr for line in meds), Decimal('0'))
    total_kg = raw_kg + med_kg
    total_value = raw_value + med_value
    rate = (total_value / total_kg).quantize(RATE, ROUND_HALF_UP) if total_kg > 0 else Decimal('0')
    return FormulaTotals(
        raw_lines=tuple(raw),
        medicine_lines=tuple(meds),
        raw_kg=raw_kg,
        medicine_kg=med_kg,
        raw_value_inr=raw_value,
        medicine_value_inr=med_value,
        total_kg=total_kg,
        total_value_inr=total_value,
        rate_per_kg_inr=rate,
    )


class _DatedRate(Protocol):
    effective_from: date
    rate_per_kg_inr: Decimal


def formula_for_day[F: _DatedRate](formulas: Sequence[F], day: date) -> F | None:
    """Latest formula whose effective_from is on or before ``day``."""
    best: F | None = None
    for formula in formulas:
        if formula.effective_from <= day and (best is None or formula.effective_from > best.effective_from):
            best = formula
    return best


def record_feed_kg(data: Mapping[str, Any]) -> Decimal:
    """Feed given that day: feed_kg, or hens + cocks feed for breeder sheets."""
    feed = _dec(data.get('feed_kg'))
    if feed > 0:
        return feed
    return _dec(data.get('feed_hens_kg')) + _dec(data.get('feed_cocks_kg'))


@dataclass(frozen=True)
class ShedFeedCost:
    feed_kg: Decimal
    cost_inr: Decimal
    days_with_feed: int
    days_without_formula: int


def shed_feed_cost(
    records: Iterable[tuple[date, Mapping[str, Any]]],
    formulas: Sequence[_DatedRate],
    *,
    from_date: date,
    to_date: date,
) -> ShedFeedCost:
    """Feed kg and Rs cost for one shed over [from_date, to_date], rate looked up per day."""
    feed_total = Decimal('0')
    cost_total = Decimal('0')
    days_fed = 0
    days_no_formula = 0
    for day, data in records:
        if day < from_date or day > to_date:
            continue
        feed = record_feed_kg(data)
        if feed <= 0:
            continue
        days_fed += 1
        feed_total += feed
        formula = formula_for_day(formulas, day)
        if formula is None:
            days_no_formula += 1
            continue
        cost_total += (feed * formula.rate_per_kg_inr).quantize(MONEY, ROUND_HALF_UP)
    return ShedFeedCost(
        feed_kg=feed_total.quantize(KG, ROUND_HALF_UP),
        cost_inr=cost_total.quantize(MONEY, ROUND_HALF_UP),
        days_with_feed=days_fed,
        days_without_formula=days_no_formula,
    )
