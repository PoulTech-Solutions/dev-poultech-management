from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_START_SUGGESTED = 'NECC SUGGESTED EGG PRICES'
_START_PREVAILING = 'Prevailing Prices'
_END_MARKERS = ('Prevailing Prices', 'Prevailing prices')

_ROW_RE = re.compile(
    r"<tr[^>]*>\s*<td[^>]*align=['\"]left['\"][^>]*>([^<]+)</td>(.*?)</tr>",
    re.IGNORECASE | re.DOTALL,
)
_CELL_RE = re.compile(r'<td[^>]*>([^<]*)</td>', re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ZoneRow:
    name: str
    daily: dict[int, Decimal]  # day of month 1..31
    sheet_average: Decimal | None = None  # NECC "Average" column for the month


def _slice_section(html: str, start_marker: str, *, stop_markers: tuple[str, ...]) -> str:
    start = html.find(start_marker)
    if start < 0:
        return ''
    section = html[start:]
    end = len(section)
    for marker in stop_markers:
        if marker == start_marker:
            continue
        pos = section.find(marker, len(start_marker))
        if pos > 0:
            end = min(end, pos)
    return section[:end]


def _parse_zone_rows(section: str) -> list[ZoneRow]:
    rows: list[ZoneRow] = []
    for match in _ROW_RE.finditer(section):
        name = match.group(1).strip()
        if not name or name.upper().startswith('NECC'):
            continue
        if name.lower().startswith('prevailing'):
            continue
        cells = _CELL_RE.findall(match.group(2))
        if not cells:
            continue
        sheet_average: Decimal | None = None
        day_cells = cells
        if len(cells) > 1:
            last = cells[-1].strip().replace(',', '')
            if last and last not in {'-', '—'}:
                try:
                    sheet_average = Decimal(last)
                    day_cells = cells[:-1]
                except InvalidOperation:
                    day_cells = cells[:-1]
        daily: dict[int, Decimal] = {}
        for day_index, raw in enumerate(day_cells, start=1):
            if day_index > 31:
                break
            token = raw.strip().replace(',', '')
            if not token or token in {'-', '—'}:
                continue
            try:
                daily[day_index] = Decimal(token)
            except InvalidOperation:
                continue
        if daily:
            rows.append(ZoneRow(name=name, daily=daily, sheet_average=sheet_average))
    return rows


def parse_necc_suggested_prices(html: str) -> list[ZoneRow]:
    section = _slice_section(html, _START_SUGGESTED, stop_markers=_END_MARKERS)
    if not section:
        raise ValueError('NECC suggested price section not found')
    rows = _parse_zone_rows(section)
    if not rows:
        raise ValueError('No NECC zone rows parsed')
    return rows


def parse_necc_prevailing_prices(html: str) -> list[ZoneRow]:
    """Second NECC table (same day columns); hubs not listed under Suggested."""
    section = _slice_section(html, _START_PREVAILING, stop_markers=())
    if not section:
        return []
    return _parse_zone_rows(section)


def parse_necc_all_egg_prices(html: str) -> list[ZoneRow]:
    """Suggested + Prevailing hubs. Suggested wins if the same name appears in both."""
    suggested = parse_necc_suggested_prices(html)
    prevailing = parse_necc_prevailing_prices(html)
    by_name = {row.name: row for row in suggested}
    for row in prevailing:
        by_name.setdefault(row.name, row)
    if not by_name:
        raise ValueError('No NECC zone rows parsed')
    return list(by_name.values())
