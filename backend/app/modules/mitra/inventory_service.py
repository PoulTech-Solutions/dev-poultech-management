"""Unit sellable inventory sync and billing customer helpers."""

from __future__ import annotations

import uuid
from decimal import Decimal

import structlog

from app.core.exceptions import AppError, NotFoundError
from app.db.models.mitra import MitraBillingCustomer, MitraUnitInventory
from app.modules.mitra.inventory import replay_inventory
from app.modules.mitra.schemas import (
    BillingCustomerCreateRequest,
    BillingCustomerListResponse,
    BillingCustomerResponse,
    FarmCustomerPriorBalanceResponse,
    FarmCustomerPriorItem,
    UnitBillingInventoryResponse,
)

log = structlog.get_logger()


class MitraInventoryMixin:
    """Mixed into MitraService — expects self._db, self._repo, _require_unit."""

    async def sync_unit_inventory(self, unit) -> MitraUnitInventory:
        daily = await self._repo.list_all_daily_records_for_unit(unit.id)
        sales = await self._repo.list_all_billing_sales_for_unit(unit.id)
        state = replay_inventory(unit=unit, daily_rows=daily, sales_rows=sales)
        row = MitraUnitInventory(
            unit_id=unit.id,
            culls_stock=state.culls_stock,
            eggs_available=state.eggs_available,
            eggs_lifetime=0,
            breakage_cumulative=0,
        )
        if state.eggs_available < 0 or state.culls_stock < 0:
            raise AppError(
                'Sellable stock cannot go below zero',
                code='mitra_billing_insufficient_stock',
            )
        row.culls_stock = max(0, state.culls_stock)
        row.eggs_available = max(0, state.eggs_available)
        saved = await self._repo.upsert_unit_inventory(row)
        return saved

    async def get_billing_inventory(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID
    ) -> UnitBillingInventoryResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        inv = await self.sync_unit_inventory(unit)
        await self._db.commit()
        return UnitBillingInventoryResponse(
            unit_id=unit.id,
            culls_stock=inv.culls_stock,
            eggs_available=inv.eggs_available,
        )

    async def list_billing_customers(
        self, owner_user_id: uuid.UUID, *, q: str | None = None, limit: int = 20
    ) -> BillingCustomerListResponse:
        rows = await self._repo.list_billing_customers(owner_user_id, q=q, limit=limit)
        return BillingCustomerListResponse(
            items=[BillingCustomerResponse.model_validate(r) for r in rows],
            total=len(rows),
        )

    async def create_billing_customer(
        self, owner_user_id: uuid.UUID, payload: BillingCustomerCreateRequest
    ) -> BillingCustomerResponse:
        row = MitraBillingCustomer(
            owner_user_id=owner_user_id,
            customer_code='',
            name=payload.name.strip(),
            contact_phone=payload.contact_phone,
            address=payload.address,
            email=payload.email,
        )
        await self._repo.add_billing_customer(row)
        await self._db.commit()
        await self._db.refresh(row)
        log.info('mitra_billing_customer_created', user_id=str(owner_user_id), customer_id=str(row.id))
        return BillingCustomerResponse.model_validate(row)

    async def upsert_billing_customer_by_name(
        self, owner_user_id: uuid.UUID, payload: BillingCustomerCreateRequest
    ) -> MitraBillingCustomer:
        """Save party when creating a bill (same name updates contact fields)."""
        rows = await self._repo.list_billing_customers(owner_user_id, q=payload.name, limit=50)
        key = payload.name.strip().casefold()
        match = next((r for r in rows if r.name.strip().casefold() == key), None)
        if match is None:
            row = MitraBillingCustomer(
                owner_user_id=owner_user_id,
                customer_code='',
                name=payload.name.strip(),
                contact_phone=payload.contact_phone,
                address=payload.address,
                email=payload.email,
            )
            return await self._repo.add_billing_customer(row)
        match.contact_phone = payload.contact_phone or match.contact_phone
        match.address = payload.address or match.address
        match.email = payload.email or match.email
        return match

    async def get_farm_customer_prior_balance(
        self,
        owner_user_id: uuid.UUID,
        farm_id: uuid.UUID,
        customer_id: uuid.UUID,
    ) -> FarmCustomerPriorBalanceResponse:
        await self._require_farm(owner_user_id, farm_id)
        customer = await self._repo.get_billing_customer(owner_user_id, customer_id)
        if customer is None:
            raise NotFoundError('Customer not found', code='mitra_billing_customer_not_found')
        open_rows = await self._repo.list_farm_customer_open_invoice_balances(
            owner_user_id, farm_id, customer_id
        )
        items = [
            FarmCustomerPriorItem(
                invoice_no=inv,
                unit_id=uid,
                sale_date=sale_date,
                balance_inr=bal,
            )
            for inv, uid, sale_date, bal in open_rows
        ]
        total = sum((item.balance_inr for item in items), Decimal('0')).quantize(Decimal('0.01'))
        return FarmCustomerPriorBalanceResponse(
            farm_id=farm_id,
            customer_id=customer_id,
            customer_code=customer.customer_code,
            total_inr=total,
            items=items,
        )


def assert_sale_stock_available(
    *,
    bill_kind: str | None,
    quantity_units: int,
    eggs_available: int,
    culls_stock: int,
) -> None:
    kind = (bill_kind or '').strip().lower()
    if kind == 'eggs' and quantity_units > eggs_available:
        raise AppError(
            'Not enough sellable eggs on this shed',
            code='mitra_billing_insufficient_eggs',
        )
    if kind == 'culls' and quantity_units > culls_stock:
        raise AppError(
            'Not enough culls stock on this shed',
            code='mitra_billing_insufficient_culls',
        )
