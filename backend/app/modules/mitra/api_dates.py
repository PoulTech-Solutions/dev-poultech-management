"""Accept calendar dates as YYYY-MM-DD or DD/MM/YYYY. Storage stays a real date."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any

from pydantic import BeforeValidator

_FORMATS = ('%Y-%m-%d', '%d/%m/%Y', '%Y/%m/%d')


def parse_optional_date(value: Any) -> date | None:
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        head = text[:10]
        for fmt in _FORMATS:
            try:
                return datetime.strptime(head, fmt).date()
            except ValueError:
                continue
    raise ValueError('Date must be YYYY-MM-DD or DD/MM/YYYY')


def parse_required_date(value: Any) -> date:
    parsed = parse_optional_date(value)
    if parsed is None:
        raise ValueError('Date is required (YYYY-MM-DD or DD/MM/YYYY)')
    return parsed


FlexibleDate = Annotated[date, BeforeValidator(parse_required_date)]
OptionalFlexibleDate = Annotated[date | None, BeforeValidator(parse_optional_date)]
