from __future__ import annotations

from enum import StrEnum

# Platform setting row (platform_billing_settings.key) that holds the programme rules.
REFERRAL_SETTINGS_KEY = 'referral_program'

# No 0/O/1/I/L: codes are read aloud and typed on phones.
CODE_ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'
CODE_LENGTH = 8


class EntryStatus(StrEnum):
    POSTED = 'posted'
    PENDING = 'pending'
    VOID = 'void'


class EntryKind(StrEnum):
    REFERRAL_REWARD = 'referral_reward'  # referrer, after the friend's first paid plan
    REFERRAL_WELCOME = 'referral_welcome'  # the friend who joined with a code
    REFERRAL_REVERSAL = 'referral_reversal'  # first payment refunded: reward taken back
    CHECKOUT_HOLD = 'checkout_hold'  # reserved while a plan checkout is open
    CHECKOUT_REFUND = 'checkout_refund'  # wallet part of a refunded plan payment
    ADMIN_CREDIT = 'admin_credit'
    ADMIN_DEBIT = 'admin_debit'


class ReferralStatus(StrEnum):
    PENDING = 'pending'
    REWARDED = 'rewarded'
    REVERSED = 'reversed'


ENTRY_DESCRIPTIONS: dict[str, str] = {
    EntryKind.REFERRAL_REWARD: 'Referral reward',
    EntryKind.REFERRAL_WELCOME: 'Welcome reward for joining with a referral code',
    EntryKind.REFERRAL_REVERSAL: 'Referral reward reversed (payment refunded)',
    EntryKind.CHECKOUT_HOLD: 'Used for plan purchase',
    EntryKind.CHECKOUT_REFUND: 'Wallet amount returned (plan refunded)',
    EntryKind.ADMIN_CREDIT: 'Credit by Poultech support',
    EntryKind.ADMIN_DEBIT: 'Debit by Poultech support',
}
