"""Owner payment details on user profile (invoices / Bill Book)."""

from __future__ import annotations

from app.db.models.profile import UserProfile


def payment_details_complete(profile: UserProfile | None) -> bool:
    if profile is None:
        return False
    holder = (profile.payment_account_holder or '').strip()
    if not holder:
        return False
    upi = (profile.payment_upi_id or '').strip()
    if upi:
        return True
    bank = (profile.payment_bank_name or '').strip()
    acct = (profile.payment_account_number or '').strip()
    ifsc = (profile.payment_ifsc or '').strip()
    return bool(bank and acct and ifsc)


def payment_snapshot_fields(profile: UserProfile | None) -> dict[str, str | bool | None]:
    return {
        'payment_account_holder': profile.payment_account_holder if profile else None,
        'payment_bank_name': profile.payment_bank_name if profile else None,
        'payment_account_number': profile.payment_account_number if profile else None,
        'payment_ifsc': profile.payment_ifsc if profile else None,
        'payment_upi_id': profile.payment_upi_id if profile else None,
        'payment_details_complete': payment_details_complete(profile),
    }
