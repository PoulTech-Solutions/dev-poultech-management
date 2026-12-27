from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.wallet.constants import CODE_LENGTH

# Hard ceilings so a typo in the admin panel cannot hand out lakhs.
MAX_REWARD_PAISE = 500_000  # Rs 5,000
MAX_ADJUST_PAISE = 1_000_000  # Rs 10,000 per manual entry


class ReferralSettings(BaseModel):
    """Programme rules, editable by billing admins without a deploy."""

    model_config = ConfigDict(extra='forbid')

    enabled: bool = True
    referrer_reward_paise: int = Field(default=10_000, ge=0, le=MAX_REWARD_PAISE)
    referee_reward_paise: int = Field(default=5_000, ge=0, le=MAX_REWARD_PAISE)
    # Share of a plan's payable amount the wallet may cover (0 = rewards only).
    wallet_max_checkout_percent: int = Field(default=50, ge=0, le=100)
    # A new account may enter a friend's code for this many days after signing up.
    apply_window_days: int = Field(default=30, ge=1, le=365)


class WalletEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    amount_paise: int
    kind: str
    status: str
    description: str
    created_at: datetime


class ReferralSummary(BaseModel):
    code: str
    share_message: str
    invited_count: int
    rewarded_count: int
    pending_count: int
    earned_paise: int
    referred_by_code: str | None
    can_apply_code: bool
    apply_code_until: datetime | None


class WalletSummary(BaseModel):
    balance_paise: int
    held_paise: int
    lifetime_earned_paise: int
    referral: ReferralSummary
    program: ReferralSettings
    entries: list[WalletEntryOut]
    entries_total: int


class WalletEntryList(BaseModel):
    items: list[WalletEntryOut]
    total: int
    limit: int
    offset: int


class ApplyReferralRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    code: str = Field(min_length=4, max_length=16)

    @field_validator('code')
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = ''.join(ch for ch in v.upper() if ch.isalnum())
        if len(cleaned) != CODE_LENGTH:
            raise ValueError(f'Referral code has {CODE_LENGTH} letters and numbers')
        return cleaned


class AdminWalletAdjustRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    # Positive credits, negative debits. Never zero.
    amount_paise: int = Field(ge=-MAX_ADJUST_PAISE, le=MAX_ADJUST_PAISE)
    reason: str = Field(min_length=5, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=64)

    @field_validator('amount_paise')
    @classmethod
    def _nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError('Amount cannot be zero')
        return v


class AdminWalletView(BaseModel):
    user_id: uuid.UUID
    email: str | None
    balance_paise: int
    held_paise: int
    referral_code: str | None
    entries: list[WalletEntryOut]
