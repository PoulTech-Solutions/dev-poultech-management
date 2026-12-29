from __future__ import annotations

from app.modules.geo.names import normalize_area_label, pick_canonical_labels


def test_normalize_area_label_rejects_placeholders() -> None:
    assert normalize_area_label('None') is None
    assert normalize_area_label(' NA ') is None
    assert normalize_area_label('Yeola.') == 'Yeola'


def test_pick_canonical_labels_merges_case_variants() -> None:
    labels = pick_canonical_labels([('maharashtra', 2), ('Maharashtra', 200)])
    assert labels == ['Maharashtra']
