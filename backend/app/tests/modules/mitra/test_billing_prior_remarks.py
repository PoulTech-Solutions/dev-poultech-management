from decimal import Decimal

from app.modules.mitra.billing_remarks import (
    append_remark,
    encode_prior_includes,
    encode_rolled_into,
    parse_prior_includes,
    parse_rolled_into,
)


def test_prior_include_roundtrip() -> None:
    snippet = encode_prior_includes([('PT-001', Decimal('100')), ('PT-002', Decimal('50.5'))])
    assert snippet
    remarks = append_remark('Party line', snippet)
    parsed = parse_prior_includes(remarks)
    assert len(parsed) == 2
    assert parsed[0][0] == 'PT-001'
    assert parsed[0][1] == Decimal('100')
    assert parsed[1][1] == Decimal('50.5')


def test_rolled_into_parse() -> None:
    remarks = append_remark(None, encode_rolled_into('PT-003'))
    assert parse_rolled_into(remarks) == 'PT-003'
