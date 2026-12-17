from datetime import date
from decimal import Decimal

from app.modules.mitra.bill_calc import quantity_to_stock_units
from app.modules.mitra.inventory import replay_inventory


class _Unit:
    hatch_date = date(2025, 1, 1)


class _Daily:
    def __init__(self, record_date: date, data: dict):
        self.record_date = record_date
        self.data = data


class _Sale:
    def __init__(self, sale_date: date, bill_kind: str, quantity: Decimal, qty_unit: str):
        self.sale_date = sale_date
        self.bill_kind = bill_kind
        self.quantity = quantity
        self.qty_unit = qty_unit
        self.item = 'Eggs'
        self.voided_at = None


def test_quantity_to_stock_units_eggs_tray():
    assert quantity_to_stock_units(kind='eggs', quantity=Decimal('2'), qty_unit='tray') == 60


def test_replay_inventory_production_minus_sale():
    unit = _Unit()
    daily = [
        _Daily(date(2025, 1, 1), {'culls_removed': 3, 'good_eggs': 100, 'broken_eggs': 5}),
    ]
    sales = [
        _Sale(date(2025, 1, 1), 'eggs', Decimal('30'), 'eggs'),
        _Sale(date(2025, 1, 1), 'culls', Decimal('1'), 'birds'),
    ]
    state = replay_inventory(unit=unit, daily_rows=daily, sales_rows=sales)
    assert state.eggs_available == 70
    assert state.culls_stock == 2


def test_replay_inventory_deducts_sales_before_hatch_day():
    """Bill date may be before hatch; sales still reduce sellable stock."""
    unit = _Unit()
    daily = [_Daily(date(2025, 1, 10), {'good_eggs': 100, 'culls_removed': 5})]
    sales = [
        _Sale(date(2024, 12, 28), 'eggs', Decimal('40'), 'eggs'),
        _Sale(date(2024, 12, 28), 'culls', Decimal('2'), 'birds'),
    ]
    state = replay_inventory(unit=unit, daily_rows=daily, sales_rows=sales)
    assert state.eggs_available == 60
    assert state.culls_stock == 3
