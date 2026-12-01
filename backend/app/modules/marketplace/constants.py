from __future__ import annotations

from enum import StrEnum

MARKETPLACE_GST_BPS = 1800  # 18%
MARKETPLACE_CATEGORIES = ('Chicks', 'Feed', 'Equipment')
CHECKOUT_TTL_MINUTES = 30
ADVANCE_PLAN_CODE = 'advance'


class ProductStatus(StrEnum):
    DRAFT = 'draft'
    ACTIVE = 'active'
    PAUSED = 'paused'
    REJECTED = 'rejected'


class StockStatus(StrEnum):
    IN_STOCK = 'in_stock'
    OUT_OF_STOCK = 'out_of_stock'
    LIMITED = 'limited'


class OrderStatus(StrEnum):
    PENDING_PAYMENT = 'pending_payment'
    PAID = 'paid'
    CONFIRMED = 'confirmed'
    DELIVERED = 'delivered'
    CANCELLED = 'cancelled'


class SellerLineStatus(StrEnum):
    PAID = 'paid'
    CONFIRMED = 'confirmed'
    DELIVERED = 'delivered'


def stock_label(status: str, qty: int) -> str:
    if status == StockStatus.OUT_OF_STOCK or qty <= 0:
        return 'Out of stock'
    if status == StockStatus.LIMITED:
        return 'Limited'
    return 'In stock'


def paise_to_inr(paise: int) -> float:
    return round(paise / 100.0, 2)


def inr_to_paise(amount: float) -> int:
    return max(0, int(round(amount * 100)))


def compute_gst(subtotal_paise: int, gst_bps: int = MARKETPLACE_GST_BPS) -> tuple[int, int]:
    tax = (subtotal_paise * gst_bps) // 10_000
    return tax, subtotal_paise + tax
