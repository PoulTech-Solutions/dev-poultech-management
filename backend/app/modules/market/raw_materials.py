"""Fixed feed raw-material catalog. Staff publish ₹/kg; names and groups stay here.

Ids match the Expo home list (utils/rawMaterials.ts). Blank notebook lines are omitted.
GNE and GNC are both kept.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal, NamedTuple

GroupId = Literal['energy', 'fiber', 'protein']


class RawMaterialSpec(NamedTuple):
    code: str
    name: str
    group: GroupId
    default_price: Decimal


RAW_MATERIAL_GROUPS: tuple[tuple[GroupId, str], ...] = (
    ('energy', 'Energy'),
    ('fiber', 'Fiber'),
    ('protein', 'Protein sources'),
)

RAW_MATERIALS: tuple[RawMaterialSpec, ...] = (
    RawMaterialSpec('maize', 'Maize', 'energy', Decimal('24.00')),
    RawMaterialSpec('bajara', 'Bajara', 'energy', Decimal('22.00')),
    RawMaterialSpec('jowari', 'Jowari', 'energy', Decimal('23.00')),
    RawMaterialSpec('wheat', 'Wheat', 'energy', Decimal('26.00')),
    RawMaterialSpec('broken-rice', 'Broken Rice', 'energy', Decimal('28.00')),
    RawMaterialSpec('rice-polish', 'Rice Polish', 'energy', Decimal('16.00')),
    RawMaterialSpec('dorb', 'DORB', 'fiber', Decimal('18.00')),
    RawMaterialSpec('soya-doc', 'Soya DOC', 'protein', Decimal('48.00')),
    RawMaterialSpec('full-fat-soya', 'Full fat soya', 'protein', Decimal('55.00')),
    RawMaterialSpec('rapeseed-doc', 'Rapeseed DOC', 'protein', Decimal('42.00')),
    RawMaterialSpec('mustard-doc', 'Mustard DOC', 'protein', Decimal('40.00')),
    RawMaterialSpec('gne', 'GNE', 'protein', Decimal('36.00')),
    RawMaterialSpec('ddgs', 'DDGS', 'protein', Decimal('22.00')),
    RawMaterialSpec('sunflower-doc', 'Sunflower DOC', 'protein', Decimal('30.00')),
    RawMaterialSpec('gnc', 'GNC', 'protein', Decimal('34.00')),
    RawMaterialSpec('cotton-seed-meal', 'Cotton seed meal', 'protein', Decimal('32.00')),
    RawMaterialSpec('fish-meal', 'Fish meal', 'protein', Decimal('85.00')),
    RawMaterialSpec('mgm', 'MGM', 'protein', Decimal('38.00')),
    RawMaterialSpec('rgm', 'RGM', 'protein', Decimal('28.00')),
    RawMaterialSpec('guar-korma', 'Guar korma', 'protein', Decimal('33.00')),
    RawMaterialSpec('soya-hi-pro', 'Soya (Hi Pro)', 'protein', Decimal('52.00')),
    RawMaterialSpec('mbm', 'MBM', 'protein', Decimal('45.00')),
)

RAW_MATERIALS_BY_CODE: dict[str, RawMaterialSpec] = {item.code: item for item in RAW_MATERIALS}
