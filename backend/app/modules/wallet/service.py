"""Wallet balance, plan checkout holds and Refer & Earn rewards.

Every money change runs while the user's `wallet_accounts` row is locked, and every
automatic entry carries a unique idempotency key, so retries, double clicks and a
webhook racing the verify call can never pay or charge twice.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

import structlog
from pydantic import ValidationError
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUserData
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.db.models.audit import AuditLog
from app.db.models.platform_billing import PlatformBillingSetting, PlatformOrder
from app.db.models.users import User
from app.db.models.wallet import Referral, ReferralCode, WalletAccount, WalletEntry
from app.modules.platform_billing.constants import OrderStatus
from app.modules.wallet.constants import (
    CODE_ALPHABET,
    CODE_LENGTH,
    ENTRY_DESCRIPTIONS,
    REFERRAL_SETTINGS_KEY,
    EntryKind,
    EntryStatus,
    ReferralStatus,
)
from app.modules.wallet.schemas import (
    AdminWalletAdjustRequest,
    AdminWalletView,
    ApplyReferralRequest,
    ReferralSettings,
    ReferralSummary,
    WalletEntryList,
    WalletEntryOut,
    WalletSummary,
)

log = structlog.get_logger()

# Razorpay will not create an order below Rs 1, so the wallet never takes the last rupee.
MIN_GATEWAY_PAISE = 100
RECENT_ENTRIES = 20


def _rupees(paise: int) -> str:
    return f'Rs {paise / 100:,.2f}'


class WalletService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ------------------------------------------------------------------ settings

    async def settings(self) -> ReferralSettings:
        row = await self._db.execute(
            select(PlatformBillingSetting.value).where(PlatformBillingSetting.key == REFERRAL_SETTINGS_KEY)
        )
        raw = row.scalar_one_or_none()
        if not raw:
            return ReferralSettings()
        try:
            return ReferralSettings.model_validate(raw)
        except ValidationError:
            # A bad row must not take checkout down; fall back and shout in the logs.
            log.error('referral_settings_invalid', value=raw)
            return ReferralSettings()

    async def save_settings(self, actor: CurrentUserData, payload: ReferralSettings) -> ReferralSettings:
        value = payload.model_dump()
        stmt = (
            pg_insert(PlatformBillingSetting)
            .values(id=uuid.uuid4(), key=REFERRAL_SETTINGS_KEY, value=value)
            .on_conflict_do_update(index_elements=['key'], set_={'value': value, 'updated_at': func.now()})
        )
        await self._db.execute(stmt)
        self._db.add(
            AuditLog(
                actor_id=actor.user_id,
                action='wallet.referral_settings.updated',
                target_type='platform_billing_setting',
                target_id=REFERRAL_SETTINGS_KEY,
                details=value,
            )
        )
        await self._db.commit()
        return payload

    # ------------------------------------------------------------------ balance

    async def _lock(self, user_id: uuid.UUID) -> None:
        await self._db.execute(
            pg_insert(WalletAccount)
            .values(user_id=user_id)
            .on_conflict_do_nothing(index_elements=['user_id'])
        )
        await self._db.execute(
            select(WalletAccount).where(WalletAccount.user_id == user_id).with_for_update()
        )

    def _live_hold(self, now: datetime):
        """A pending hold still reserves money only while its checkout can be paid."""
        return and_(
            WalletEntry.status == EntryStatus.PENDING,
            PlatformOrder.status.in_([OrderStatus.PENDING, OrderStatus.PAID]),
            or_(
                PlatformOrder.status == OrderStatus.PAID,
                PlatformOrder.expires_at.is_(None),
                PlatformOrder.expires_at > now,
            ),
        )

    async def balances(self, user_id: uuid.UUID) -> tuple[int, int]:
        """(available, held) in paise."""
        now = datetime.now(UTC)
        row = await self._db.execute(
            select(
                func.coalesce(
                    func.sum(
                        case((WalletEntry.status == EntryStatus.POSTED, WalletEntry.amount_paise), else_=0)
                    ),
                    0,
                ),
                func.coalesce(func.sum(case((self._live_hold(now), -WalletEntry.amount_paise), else_=0)), 0),
            )
            .select_from(WalletEntry)
            .outerjoin(PlatformOrder, PlatformOrder.id == WalletEntry.order_id)
            .where(WalletEntry.user_id == user_id)
        )
        posted, held = row.one()
        posted, held = int(posted), int(held)
        return posted - held, held

    async def _add_entry(
        self,
        *,
        user_id: uuid.UUID,
        amount_paise: int,
        kind: EntryKind,
        status: EntryStatus,
        key: str,
        order_id: uuid.UUID | None = None,
        referral_id: uuid.UUID | None = None,
        note: str | None = None,
        created_by_id: uuid.UUID | None = None,
        description: str | None = None,
    ) -> WalletEntry | None:
        """Insert once. Returns None when this key was already written (a retry)."""
        stmt = (
            pg_insert(WalletEntry)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                amount_paise=amount_paise,
                kind=kind,
                status=status,
                idempotency_key=key,
                order_id=order_id,
                referral_id=referral_id,
                note=note,
                created_by_id=created_by_id,
                description=description or ENTRY_DESCRIPTIONS[kind],
            )
            .on_conflict_do_nothing(index_elements=['idempotency_key'])
            .returning(WalletEntry.id)
        )
        new_id = (await self._db.execute(stmt)).scalar_one_or_none()
        if new_id is None:
            return None
        return await self._db.get(WalletEntry, new_id)

    # ------------------------------------------------------------------ referral code

    async def ensure_code(self, user_id: uuid.UUID) -> str:
        found = await self._db.get(ReferralCode, user_id)
        if found:
            return found.code
        for _ in range(8):
            code = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            try:
                async with self._db.begin_nested():
                    self._db.add(ReferralCode(user_id=user_id, code=code))
                return code
            except IntegrityError:
                # Either the code is taken (retry) or a parallel request made ours.
                again = await self._db.get(ReferralCode, user_id)
                if again:
                    return again.code
        raise AppError('Could not create a referral code. Try again.', code='wallet_code_unavailable')

    # ------------------------------------------------------------------ user views

    async def _entries(self, user_id: uuid.UUID, *, limit: int, offset: int) -> tuple[list[WalletEntry], int]:
        visible = and_(WalletEntry.user_id == user_id, WalletEntry.status != EntryStatus.VOID)
        total = (
            await self._db.execute(select(func.count()).select_from(WalletEntry).where(visible))
        ).scalar_one()
        rows = (
            await self._db.execute(
                select(WalletEntry)
                .where(visible)
                .order_by(WalletEntry.created_at.desc(), WalletEntry.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars()
        return list(rows), int(total)

    async def _visible_entries(
        self, user_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[WalletEntryOut], int]:
        """Hide holds of checkouts that were never paid: the money is back, nothing happened."""
        rows, total = await self._entries(user_id, limit=limit, offset=offset)
        now = datetime.now(UTC)
        order_ids = [r.order_id for r in rows if r.status == EntryStatus.PENDING and r.order_id]
        live: set[uuid.UUID] = set()
        if order_ids:
            found = await self._db.execute(
                select(PlatformOrder.id).where(
                    PlatformOrder.id.in_(order_ids),
                    or_(
                        PlatformOrder.status == OrderStatus.PAID,
                        and_(
                            PlatformOrder.status == OrderStatus.PENDING,
                            or_(PlatformOrder.expires_at.is_(None), PlatformOrder.expires_at > now),
                        ),
                    ),
                )
            )
            live = set(found.scalars())
        out = [
            WalletEntryOut.model_validate(r)
            for r in rows
            if r.status != EntryStatus.PENDING or (r.order_id in live)
        ]
        return out, total

    async def summary(self, user: CurrentUserData) -> WalletSummary:
        program = await self.settings()
        code = await self.ensure_code(user.user_id)
        available, held = await self.balances(user.user_id)
        earned = (
            await self._db.execute(
                select(func.coalesce(func.sum(WalletEntry.amount_paise), 0)).where(
                    WalletEntry.user_id == user.user_id,
                    WalletEntry.status == EntryStatus.POSTED,
                    WalletEntry.kind.in_(
                        [EntryKind.REFERRAL_REWARD, EntryKind.REFERRAL_WELCOME, EntryKind.REFERRAL_REVERSAL]
                    ),
                )
            )
        ).scalar_one()
        counts = dict(
            (
                await self._db.execute(
                    select(Referral.status, func.count())
                    .where(Referral.referrer_user_id == user.user_id)
                    .group_by(Referral.status)
                )
            ).all()
        )
        mine = (
            await self._db.execute(select(Referral).where(Referral.referee_user_id == user.user_id))
        ).scalar_one_or_none()
        can_apply, until = await self._apply_window(user.user_id, program, already_referred=mine is not None)
        entries, total = await self._visible_entries(user.user_id, limit=RECENT_ENTRIES, offset=0)
        await self._db.commit()  # keeps a freshly created referral code
        return WalletSummary(
            balance_paise=available,
            held_paise=held,
            lifetime_earned_paise=max(0, int(earned)),
            referral=ReferralSummary(
                code=code,
                share_message=(
                    f'Join me on Poultech Solution and manage your poultry farm. '
                    f'Use my referral code {code} when you sign up.'
                ),
                invited_count=sum(int(v) for v in counts.values()),
                rewarded_count=int(counts.get(ReferralStatus.REWARDED, 0)),
                pending_count=int(counts.get(ReferralStatus.PENDING, 0)),
                earned_paise=max(0, int(earned)),
                referred_by_code=mine.code if mine else None,
                can_apply_code=can_apply,
                apply_code_until=until,
            ),
            program=program,
            entries=entries,
            entries_total=total,
        )

    async def list_entries(self, user: CurrentUserData, *, limit: int, offset: int) -> WalletEntryList:
        items, total = await self._visible_entries(user.user_id, limit=limit, offset=offset)
        return WalletEntryList(items=items, total=total, limit=limit, offset=offset)

    async def _has_paid_order(self, user_id: uuid.UUID) -> bool:
        row = await self._db.execute(
            select(PlatformOrder.id)
            .where(PlatformOrder.user_id == user_id, PlatformOrder.status == OrderStatus.PAID)
            .limit(1)
        )
        return row.scalar_one_or_none() is not None

    async def _apply_window(
        self, user_id: uuid.UUID, program: ReferralSettings, *, already_referred: bool
    ) -> tuple[bool, datetime | None]:
        if already_referred or not program.enabled:
            return False, None
        created = (await self._db.execute(select(User.created_at).where(User.id == user_id))).scalar_one()
        until = created + timedelta(days=program.apply_window_days)
        if datetime.now(UTC) > until or await self._has_paid_order(user_id):
            return False, None
        return True, until

    async def apply_code(self, user: CurrentUserData, payload: ApplyReferralRequest) -> ReferralSummary:
        program = await self.settings()
        if not program.enabled:
            raise AppError('Refer & Earn is paused right now.', code='referral_disabled')
        existing = (
            await self._db.execute(select(Referral).where(Referral.referee_user_id == user.user_id))
        ).scalar_one_or_none()
        if existing:
            raise ConflictError('You have already used a referral code.', code='referral_already_applied')
        allowed, _ = await self._apply_window(user.user_id, program, already_referred=False)
        if not allowed:
            raise AppError(
                f'A referral code can only be added within {program.apply_window_days} days of signing up '
                'and before your first plan purchase.',
                code='referral_window_closed',
            )
        owner = (
            await self._db.execute(select(ReferralCode).where(ReferralCode.code == payload.code))
        ).scalar_one_or_none()
        if owner is None:
            raise NotFoundError(
                'This referral code does not exist. Check it and try again.', code='referral_code_unknown'
            )
        if owner.user_id == user.user_id:
            raise AppError('You cannot use your own referral code.', code='referral_self')
        referrer_active = (
            await self._db.execute(
                select(User.id).where(
                    User.id == owner.user_id, User.is_active.is_(True), User.deleted_at.is_(None)
                )
            )
        ).scalar_one_or_none()
        if referrer_active is None:
            raise NotFoundError('This referral code is no longer active.', code='referral_code_unknown')
        loop = (
            await self._db.execute(
                select(Referral.id).where(
                    Referral.referrer_user_id == user.user_id, Referral.referee_user_id == owner.user_id
                )
            )
        ).scalar_one_or_none()
        if loop:
            raise AppError('You invited this person, so you cannot use their code.', code='referral_loop')
        try:
            async with self._db.begin_nested():
                self._db.add(
                    Referral(
                        referrer_user_id=owner.user_id,
                        referee_user_id=user.user_id,
                        code=owner.code,
                        status=ReferralStatus.PENDING,
                    )
                )
        except IntegrityError:
            raise ConflictError(
                'You have already used a referral code.', code='referral_already_applied'
            ) from None
        await self._db.commit()
        log.info('referral_applied', referee=str(user.user_id), referrer=str(owner.user_id))
        return (await self.summary(user)).referral

    # ------------------------------------------------------------------ checkout integration

    async def plan_wallet_use(self, user_id: uuid.UUID, payable_paise: int) -> int:
        """How much of this payable amount the wallet may cover right now (no lock, preview only)."""
        program = await self.settings()
        if payable_paise <= MIN_GATEWAY_PAISE or program.wallet_max_checkout_percent == 0:
            return 0
        cap = min(
            payable_paise * program.wallet_max_checkout_percent // 100, payable_paise - MIN_GATEWAY_PAISE
        )
        available, _ = await self.balances(user_id)
        return max(0, min(available, cap))

    async def hold_for_order(self, order: PlatformOrder, requested_paise: int) -> int:
        """Reserve wallet money for a new checkout. Caller commits. Returns what was held."""
        if requested_paise <= 0:
            return 0
        await self._lock(order.user_id)
        available, _ = await self.balances(order.user_id)
        amount = min(requested_paise, available)
        if amount <= 0:
            return 0
        await self._add_entry(
            user_id=order.user_id,
            amount_paise=-amount,
            kind=EntryKind.CHECKOUT_HOLD,
            status=EntryStatus.PENDING,
            key=f'checkout_hold:{order.id}',
            order_id=order.id,
        )
        return amount

    async def on_order_paid(self, order: PlatformOrder) -> None:
        """Settle the hold and pay referral rewards. Runs inside the payment transaction."""
        if order.wallet_paise > 0:
            await self._lock(order.user_id)
            hold = (
                await self._db.execute(
                    select(WalletEntry).where(WalletEntry.idempotency_key == f'checkout_hold:{order.id}')
                )
            ).scalar_one_or_none()
            if hold is not None and hold.status == EntryStatus.PENDING:
                hold.status = EntryStatus.POSTED
            elif hold is None:
                log.error('wallet_hold_missing', order_id=str(order.id))
        await self._reward_referral(order)

    async def _reward_referral(self, order: PlatformOrder) -> None:
        referral = (
            await self._db.execute(
                select(Referral).where(Referral.referee_user_id == order.user_id).with_for_update()
            )
        ).scalar_one_or_none()
        if referral is None or referral.status != ReferralStatus.PENDING:
            return
        paid_count = (
            await self._db.execute(
                select(func.count())
                .select_from(PlatformOrder)
                .where(PlatformOrder.user_id == order.user_id, PlatformOrder.status == OrderStatus.PAID)
            )
        ).scalar_one()
        if paid_count != 1:
            return  # only the very first paid plan earns the reward
        program = await self.settings()
        if not program.enabled:
            return
        now = datetime.now(UTC)
        if program.referrer_reward_paise:
            await self._lock(referral.referrer_user_id)
            await self._add_entry(
                user_id=referral.referrer_user_id,
                amount_paise=program.referrer_reward_paise,
                kind=EntryKind.REFERRAL_REWARD,
                status=EntryStatus.POSTED,
                key=f'referral_reward:{referral.id}',
                referral_id=referral.id,
                order_id=order.id,
            )
        if program.referee_reward_paise:
            await self._lock(referral.referee_user_id)
            await self._add_entry(
                user_id=referral.referee_user_id,
                amount_paise=program.referee_reward_paise,
                kind=EntryKind.REFERRAL_WELCOME,
                status=EntryStatus.POSTED,
                key=f'referral_welcome:{referral.id}',
                referral_id=referral.id,
                order_id=order.id,
            )
        referral.status = ReferralStatus.REWARDED
        referral.rewarded_at = now
        referral.rewarded_order_id = order.id
        referral.referrer_reward_paise = program.referrer_reward_paise
        referral.referee_reward_paise = program.referee_reward_paise
        log.info('referral_rewarded', referral_id=str(referral.id), order_id=str(order.id))

    async def on_payment_refunded(
        self, order: PlatformOrder, *, refunded_paise: int, paid_paise: int
    ) -> None:
        """Give back the wallet part of a refunded plan and take back a referral reward it earned."""
        full = paid_paise <= 0 or refunded_paise >= paid_paise
        if order.wallet_paise > 0:
            back = order.wallet_paise if full else order.wallet_paise * refunded_paise // paid_paise
            if back > 0:
                await self._lock(order.user_id)
                await self._add_entry(
                    user_id=order.user_id,
                    amount_paise=back,
                    kind=EntryKind.CHECKOUT_REFUND,
                    status=EntryStatus.POSTED,
                    key=f'checkout_refund:{order.id}',
                    order_id=order.id,
                )
        if not full:
            return
        referral = (
            await self._db.execute(
                select(Referral).where(Referral.rewarded_order_id == order.id).with_for_update()
            )
        ).scalar_one_or_none()
        if referral is None or referral.status != ReferralStatus.REWARDED:
            return
        for user_id, amount, tag in (
            (referral.referrer_user_id, referral.referrer_reward_paise, 'referrer'),
            (referral.referee_user_id, referral.referee_reward_paise, 'referee'),
        ):
            if amount <= 0:
                continue
            await self._lock(user_id)
            available, _ = await self.balances(user_id)
            # Take back what is still there; never push a wallet below zero.
            take = min(amount, max(0, available))
            if take > 0:
                await self._add_entry(
                    user_id=user_id,
                    amount_paise=-take,
                    kind=EntryKind.REFERRAL_REVERSAL,
                    status=EntryStatus.POSTED,
                    key=f'referral_reversal:{referral.id}:{tag}',
                    referral_id=referral.id,
                    order_id=order.id,
                )
        referral.status = ReferralStatus.REVERSED
        referral.reversed_at = datetime.now(UTC)

    # ------------------------------------------------------------------ admin

    async def admin_view(self, user_id: uuid.UUID) -> AdminWalletView:
        user = await self._db.get(User, user_id)
        if user is None:
            raise NotFoundError('User not found', code='user_not_found')
        available, held = await self.balances(user_id)
        code = await self._db.get(ReferralCode, user_id)
        entries, _ = await self._visible_entries(user_id, limit=50, offset=0)
        return AdminWalletView(
            user_id=user_id,
            email=user.email,
            balance_paise=available,
            held_paise=held,
            referral_code=code.code if code else None,
            entries=entries,
        )

    async def admin_adjust(
        self, actor: CurrentUserData, user_id: uuid.UUID, payload: AdminWalletAdjustRequest
    ) -> AdminWalletView:
        if await self._db.get(User, user_id) is None:
            raise NotFoundError('User not found', code='user_not_found')
        await self._lock(user_id)
        if payload.amount_paise < 0:
            available, _ = await self.balances(user_id)
            if available + payload.amount_paise < 0:
                raise AppError(
                    f'Wallet has only {_rupees(available)} available.', code='wallet_insufficient_balance'
                )
        kind = EntryKind.ADMIN_CREDIT if payload.amount_paise > 0 else EntryKind.ADMIN_DEBIT
        entry = await self._add_entry(
            user_id=user_id,
            amount_paise=payload.amount_paise,
            kind=kind,
            status=EntryStatus.POSTED,
            key=f'admin:{payload.idempotency_key}',
            note=payload.reason,
            created_by_id=actor.user_id,
        )
        if entry is not None:
            self._db.add(
                AuditLog(
                    actor_id=actor.user_id,
                    action='wallet.admin_adjust',
                    target_type='wallet_entry',
                    target_id=str(entry.id),
                    details={
                        'user_id': str(user_id),
                        'amount_paise': payload.amount_paise,
                        'reason': payload.reason,
                    },
                )
            )
        await self._db.commit()
        return await self.admin_view(user_id)
