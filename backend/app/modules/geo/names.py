"""Normalize and validate geo catalog labels (state/district/tehsil/taluk)."""

from __future__ import annotations

JUNK_GEO_LABELS = frozenset({'', '-', 'n/a', 'na', 'nil', 'none', 'null'})


def junk_labels_for_sql() -> tuple[str, ...]:
    """Placeholder tokens to exclude from SQL `NOT IN` filters (non-empty)."""

    return tuple(sorted(JUNK_GEO_LABELS - {''}))


def normalize_area_label(value: str | None) -> str | None:
    """Trim, drop trailing '.', reject placeholder tokens like NA/None."""

    if value is None:
        return None
    text = ' '.join(str(value).split()).strip().rstrip('.')
    if not text or text.lower() in JUNK_GEO_LABELS:
        return None
    return text


def pick_canonical_labels(rows: list[tuple[str, int]]) -> list[str]:
    """Merge spelling variants: same casefold → label with the highest pin count."""

    by_fold: dict[str, tuple[str, int]] = {}
    for raw, count in rows:
        cleaned = normalize_area_label(raw)
        if not cleaned:
            continue
        key = cleaned.casefold()
        prev = by_fold.get(key)
        cnt = int(count)
        if prev is None or cnt > prev[1] or (cnt == prev[1] and len(cleaned) < len(prev[0])):
            by_fold[key] = (cleaned, cnt)
    return sorted(label for label, _ in by_fold.values())
