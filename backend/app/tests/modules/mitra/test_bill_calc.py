from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.mitra.bill_calc import (
    compute_bill_amount,
    infer_bill_kind_from_sale,
    quantity_to_stock_units,
)
from app.modules.mitra.billing_schemas import BillingSaleCreateRequest


def _sale(**overrides: object) -> BillingSaleCreateRequest:
    body: dict[str, object] = {
        'invoice_no': 'PT-1',
        'sale_date': '2026-12-08',
        'buyer': 'Trader',
        'item': 'Eggs',
        'quantity': '2',
        'qty_unit': 'tray',
        'rate_inr': '300',
        'bill_kind': 'eggs',
        'rate_unit': 'per_tray',
    }
    body.update(overrides)
    return BillingSaleCreateRequest.model_validate(body)


def test_egg_rate_per_tray_and_box() -> None:
    assert compute_bill_amount(
        kind='eggs', quantity=Decimal('2'), rate=Decimal('300'), rate_unit='per_tray', qty_unit='tray'
    ) == Decimal('600.00')
    assert compute_bill_amount(
        kind='eggs',
        quantity=Decimal('1'),
        rate=Decimal('300'),
        rate_unit='Per tray',
        qty_unit='Box (10 tray)',
    ) == Decimal('3000.00')


def test_egg_rate_per_egg_and_per_100() -> None:
    assert compute_bill_amount(
        kind='eggs', quantity=Decimal('10'), rate=Decimal('5'), rate_unit='per_egg', qty_unit='eggs'
    ) == Decimal('50.00')
    assert compute_bill_amount(
        kind='eggs', quantity=Decimal('10'), rate=Decimal('5'), rate_unit='per_egg', qty_unit='tray'
    ) == Decimal('1500.00')
    assert compute_bill_amount(
        kind='eggs', quantity=Decimal('10'), rate=Decimal('500'), rate_unit='per_100_eggs', qty_unit='eggs'
    ) == Decimal('50.00')
    assert compute_bill_amount(
        kind='eggs', quantity=Decimal('1'), rate=Decimal('500'), rate_unit='per_100_eggs', qty_unit='box'
    ) == Decimal('1500.00')


def test_per_tray_rate_accepts_loose_eggs() -> None:
    assert compute_bill_amount(
        kind='eggs', quantity=Decimal('10'), rate=Decimal('300'), rate_unit='per_tray', qty_unit='eggs'
    ) == Decimal('100.00')


def test_litter_culls_and_gunny_match_one_unit() -> None:
    assert compute_bill_amount(
        kind='litter', quantity=Decimal('5'), rate=Decimal('20'), rate_unit='per_bag', qty_unit='bag'
    ) == Decimal('100.00')
    assert compute_bill_amount(
        kind='culls', quantity=Decimal('12'), rate=Decimal('80'), rate_unit='per_bird', qty_unit='birds'
    ) == Decimal('960.00')
    assert compute_bill_amount(
        kind='gunny', quantity=Decimal('40'), rate=Decimal('15'), rate_unit='per_bag', qty_unit='bags'
    ) == Decimal('600.00')
    with pytest.raises(ValueError, match='must match'):
        compute_bill_amount(
            kind='culls', quantity=Decimal('12'), rate=Decimal('80'), rate_unit='per_bird', qty_unit='kg'
        )


def test_create_request_stores_the_checked_amount() -> None:
    sale = _sale()
    assert sale.amount_inr == Decimal('600.00')


def test_create_request_rejects_a_wrong_amount() -> None:
    with pytest.raises(ValidationError):
        _sale(amount_inr='10')


def test_quantity_to_stock_units_culls_birds() -> None:
    assert quantity_to_stock_units(kind='culls', quantity=Decimal('4'), qty_unit='birds') == 4


def test_quantity_to_stock_units_rejects_culls_kg_for_stock() -> None:
    with pytest.raises(ValueError, match='birds'):
        quantity_to_stock_units(kind='culls', quantity=Decimal('10'), qty_unit='kg')


def test_infer_bill_kind_legacy_tray_and_culls_item() -> None:
    assert infer_bill_kind_from_sale(bill_kind=None, qty_unit='tray', item='Eggs') == 'eggs'
    assert infer_bill_kind_from_sale(bill_kind=None, qty_unit='birds', item='Layer culls') == 'culls'
    assert infer_bill_kind_from_sale(bill_kind=None, qty_unit='birds', item='Broiler live') == ''
