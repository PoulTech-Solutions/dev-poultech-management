"""Structured snippets inside mitra billing sale remarks."""

from __future__ import annotations

from decimal import Decimal

PRIOR_PREFIX = 'PRIOR:'
ROLLED_INTO_PREFIX = 'ROLLED_INTO:'


def encode_prior_includes(parts: list[tuple[str, Decimal]]) -> str | None:
    if not parts:
        return None
    body = '|'.join(f'{inv}:{amt.quantize(Decimal("0.01"))}' for inv, amt in parts)
    return f'{PRIOR_PREFIX}{body}'


def encode_rolled_into(target_invoice_no: str) -> str:
    return f'{ROLLED_INTO_PREFIX}{target_invoice_no.strip()}'


def append_remark(existing: str | None, snippet: str) -> str:
    base = (existing or '').strip()
    if not base:
        return snippet
    if snippet in base:
        return base
    return f'{base} · {snippet}'


def parse_prior_includes(remarks: str | None) -> list[tuple[str, Decimal]]:
    if not remarks:
        return []
    for part in remarks.split(' · '):
        if part.startswith(PRIOR_PREFIX):
            body = part[len(PRIOR_PREFIX) :]
            out: list[tuple[str, Decimal]] = []
            for chunk in body.split('|'):
                if ':' not in chunk:
                    continue
                inv, amt = chunk.split(':', 1)
                inv = inv.strip()
                if not inv:
                    continue
                try:
                    out.append((inv, Decimal(amt.strip())))
                except (ValueError, ArithmeticError):
                    continue
            return out
    return []


def parse_rolled_into(remarks: str | None) -> str | None:
    if not remarks:
        return None
    for part in remarks.split(' · '):
        if part.startswith(ROLLED_INTO_PREFIX):
            tail = part[len(ROLLED_INTO_PREFIX) :].strip()
            return tail or None
    return None
