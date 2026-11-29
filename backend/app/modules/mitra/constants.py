from __future__ import annotations

from enum import StrEnum

MAX_FARM_UNITS_PER_OWNER = 10
MITRA_UNIT_RESTORE_DAYS = 30


class FarmUnitType(StrEnum):
    LAYER = 'layer'
    BROILER = 'broiler'
    PULLET = 'pullet'
    BREEDER = 'breeder'
    HATCHERY = 'hatchery'
    KADAKNATH = 'kadaknath'
    DUCK_LAYER = 'duck_layer'
    DUCK_MEAT = 'duck_meat'
    QUAIL = 'quail'
    TURKEY = 'turkey'
    DESI = 'desi'


DAILY_RECORD_TYPES: frozenset[FarmUnitType] = frozenset(
    t for t in FarmUnitType if t is not FarmUnitType.HATCHERY
)


def farm_type_catalog() -> list[dict[str, str | bool]]:
    """Stable metadata for GET /mitra/farm-types (no DB)."""
    return [
        {
            'value': t.value,
            'supports_daily_records': t in DAILY_RECORD_TYPES,
        }
        for t in FarmUnitType
    ]
