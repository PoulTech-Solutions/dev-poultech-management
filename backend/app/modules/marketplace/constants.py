from __future__ import annotations

from enum import StrEnum

MARKETPLACE_GST_BPS = 1800  # 18%
MARKETPLACE_FEE_BPS = 500  # 5% platform fee on seller gross
MARKETPLACE_SETTLEMENT_HOLD_DAYS = 3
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


class CheckoutStatus(StrEnum):
    PENDING_PAYMENT = 'pending_payment'
    PAID = 'paid'
    CANCELLED = 'cancelled'
    REFUNDED = 'refunded'


class PaymentStatus(StrEnum):
    CREATED = 'created'
    PENDING = 'pending'
    CAPTURED = 'captured'
    FAILED = 'failed'
    REFUNDED = 'refunded'


class OrderStatus(StrEnum):
    PENDING_PAYMENT = 'pending_payment'
    PAID = 'paid'
    ACCEPTED = 'accepted'
    SHIPPED = 'shipped'
    DELIVERED = 'delivered'
    COMPLETED = 'completed'
    CANCELLED = 'cancelled'
    REFUNDED = 'refunded'
    # Legacy alias used in older seller flows
    CONFIRMED = 'accepted'


class SellerLineStatus(StrEnum):
    PAID = 'paid'
    ACCEPTED = 'accepted'
    CONFIRMED = 'confirmed'  # legacy synonym of accepted
    SHIPPED = 'shipped'
    DELIVERED = 'delivered'
    CANCELLED = 'cancelled'
    REFUNDED = 'refunded'


class SettlementStatus(StrEnum):
    HELD = 'held'
    PAYABLE = 'payable'
    PAID = 'paid'
    FAILED = 'failed'
    REVERSED = 'reversed'


def stock_label(status: str, qty: int) -> str:
    if status == StockStatus.OUT_OF_STOCK or qty <= 0:
        return 'Out of stock'
    if status == StockStatus.LIMITED:
        return 'Limited'
    return 'In stock'


def paise_to_inr(paise: int) -> float:
    return round(paise / 100.0, 2)


def inr_to_paise(amount: float) -> int:
    return max(0, round(amount * 100))


def compute_gst(subtotal_paise: int, gst_bps: int = MARKETPLACE_GST_BPS) -> tuple[int, int]:
    tax = (subtotal_paise * gst_bps) // 10_000
    return tax, subtotal_paise + tax


def compute_platform_fee(gross_paise: int, fee_bps: int = MARKETPLACE_FEE_BPS) -> tuple[int, int]:
    fee = (gross_paise * fee_bps) // 10_000
    return fee, max(0, gross_paise - fee)


def normalize_seller_status(status: str) -> str:
    if status == 'confirmed':
        return SellerLineStatus.ACCEPTED
    return status
