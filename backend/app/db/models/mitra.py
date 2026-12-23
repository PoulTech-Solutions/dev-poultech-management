from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.users import User


class MitraFarm(Base, UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Parent farm grouping one or more sheds (mitra_farm_units)."""

    __tablename__ = 'mitra_farms'

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    district: Mapped[str] = mapped_column(String(100), nullable=False)
    tehsil: Mapped[str | None] = mapped_column(String(100))
    village_city: Mapped[str | None] = mapped_column(String(100))
    pincode: Mapped[str | None] = mapped_column(String(6))
    address_line1: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text())

    owner: Mapped[User] = relationship(lazy='raise')
    units: Mapped[list[MitraFarmUnit]] = relationship(
        'MitraFarmUnit',
        back_populates='farm',
        lazy='raise',
        foreign_keys='MitraFarmUnit.farm_id',
    )

    __table_args__ = (
        CheckConstraint("contact_phone ~ '^[+]91[6-9][0-9]{9}$'", name='ck_mitra_farms_phone'),
        CheckConstraint("pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$'", name='ck_mitra_farms_pincode'),
        Index(
            'ix_mitra_farms_owner_active',
            'owner_user_id',
            postgresql_where=text('deleted_at IS NULL'),
        ),
    )


class MitraFarmUnit(Base, UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Shed under a Mitra farm. Name is server-assigned (Shed 1, Shed 2, …)."""

    __tablename__ = 'mitra_farm_units'

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    farm_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farms.id', ondelete='CASCADE'), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    farm_type: Mapped[str] = mapped_column(String(32), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    district: Mapped[str] = mapped_column(String(100), nullable=False)
    tehsil: Mapped[str | None] = mapped_column(String(100))
    village_city: Mapped[str | None] = mapped_column(String(100))
    pincode: Mapped[str | None] = mapped_column(String(6))
    address_line1: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text())
    hatch_date: Mapped[date | None] = mapped_column(Date())
    grower_purchase_date: Mapped[date | None] = mapped_column(Date())
    pullet_purchase_date: Mapped[date | None] = mapped_column(Date())
    hen_housed_date: Mapped[date | None] = mapped_column(Date())
    flock_entry_anchor: Mapped[str | None] = mapped_column(String(8))
    chicks_received: Mapped[int | None] = mapped_column()
    transport_mortality: Mapped[int] = mapped_column(default=0, server_default='0')
    birds_placed: Mapped[int | None] = mapped_column()
    proprietor: Mapped[str | None] = mapped_column(String(200))

    owner: Mapped[User] = relationship(lazy='raise')
    farm: Mapped[MitraFarm] = relationship(
        'MitraFarm', back_populates='units', lazy='raise', foreign_keys=[farm_id]
    )

    __table_args__ = (
        CheckConstraint(
            "farm_type IN ("
            "'layer','broiler','pullet','breeder','hatchery',"
            "'kadaknath','duck_layer','duck_meat','quail','turkey','desi'"
            ")",
            name='ck_mitra_farm_units_type',
        ),
        CheckConstraint("contact_phone ~ '^[+]91[6-9][0-9]{9}$'", name='ck_mitra_farm_units_phone'),
        CheckConstraint("pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$'", name='ck_mitra_farm_units_pincode'),
        CheckConstraint('transport_mortality >= 0', name='ck_mitra_farm_units_transport_mort'),
        CheckConstraint(
            "flock_entry_anchor IS NULL OR flock_entry_anchor IN ('hatch','gpd','ppd','hhd')",
            name='ck_mitra_farm_units_flock_anchor',
        ),
        Index(
            'ix_mitra_farm_units_owner_active',
            'owner_user_id',
            postgresql_where=text('deleted_at IS NULL'),
        ),
        Index(
            'ix_mitra_farm_units_farm_active',
            'farm_id',
            postgresql_where=text('deleted_at IS NULL'),
        ),
    )


class MitraDailyRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'mitra_daily_records'

    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='CASCADE'), nullable=False, index=True
    )
    record_date: Mapped[date] = mapped_column(Date(), nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False)

    unit: Mapped[MitraFarmUnit] = relationship(lazy='raise')

    __table_args__ = (
        UniqueConstraint('unit_id', 'record_date', name='uq_mitra_daily_unit_date'),
        Index('ix_mitra_daily_records_unit_date', 'unit_id', 'record_date'),
    )


class MitraHatcheryBatch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'mitra_hatchery_batches'

    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='CASCADE'), nullable=False, index=True
    )
    batch_code: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False)

    unit: Mapped[MitraFarmUnit] = relationship(lazy='raise')

    __table_args__ = (UniqueConstraint('unit_id', 'batch_code', name='uq_mitra_hatchery_batch_code'),)


class MitraBillingSale(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'mitra_billing_sales'

    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='RESTRICT'), nullable=False, index=True
    )
    invoice_no: Mapped[str] = mapped_column(String(64), nullable=False)
    sale_date: Mapped[date] = mapped_column(Date(), nullable=False)
    flock_batch_ref: Mapped[str | None] = mapped_column(String(64))
    buyer: Mapped[str] = mapped_column(String(200), nullable=False)
    item: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    qty_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    rate_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    pay_mode: Mapped[str | None] = mapped_column(String(32))
    received_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    balance_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text())
    invoice_kind: Mapped[str] = mapped_column(String(20), nullable=False, server_default='receipt')
    hsn_sac: Mapped[str | None] = mapped_column(String(12))
    buyer_gstin: Mapped[str | None] = mapped_column(String(15))
    place_of_supply_state: Mapped[str | None] = mapped_column(String(2))
    supply_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default='exempt')
    tax_inclusive: Mapped[bool] = mapped_column(nullable=False, server_default='false')
    taxable_value_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default='0'
    )
    gst_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, server_default='0')
    cgst_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default='0')
    sgst_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default='0')
    igst_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default='0')
    total_tax_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default='0')
    bill_kind: Mapped[str | None] = mapped_column(String(16))
    hamali_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default='0')
    transport_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default='0')
    billing_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('mitra_billing_customers.id', ondelete='SET NULL'), nullable=True, index=True
    )
    included_prior_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default='0'
    )
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # Same invoice_no may appear on multiple rows (one row = one line item).
        Index('ix_mitra_billing_sales_unit_invoice', 'unit_id', 'invoice_no'),
        CheckConstraint(
            "invoice_kind IN ('tax_invoice','bill_of_supply','receipt')",
            name='ck_mitra_billing_invoice_kind',
        ),
        CheckConstraint(
            "supply_type IN ('intra_state','inter_state','exempt')",
            name='ck_mitra_billing_supply_type',
        ),
        Index('ix_mitra_billing_sales_unit_date', 'unit_id', 'sale_date'),
        Index('ix_mitra_billing_sales_unit_voided', 'unit_id', 'voided_at'),
        CheckConstraint('amount_inr >= 0', name='ck_mitra_billing_amount_nonneg'),
        CheckConstraint('received_inr >= 0', name='ck_mitra_billing_received_nonneg'),
        CheckConstraint('balance_inr >= 0', name='ck_mitra_billing_balance_nonneg'),
        CheckConstraint(
            "bill_kind IS NULL OR bill_kind IN ('eggs','litter','culls','gunny')",
            name='ck_mitra_billing_bill_kind',
        ),
    )


class MitraUnitInventory(Base):
    __tablename__ = 'mitra_unit_inventory'

    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='CASCADE'), primary_key=True
    )
    culls_stock: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    eggs_available: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    eggs_lifetime: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    breakage_cumulative: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text('now()')
    )

    __table_args__ = (
        CheckConstraint('culls_stock >= 0', name='ck_mitra_unit_inventory_culls_nonneg'),
        CheckConstraint('eggs_available >= 0', name='ck_mitra_unit_inventory_eggs_avail_nonneg'),
        CheckConstraint('eggs_lifetime >= 0', name='ck_mitra_unit_inventory_eggs_life_nonneg'),
        CheckConstraint('breakage_cumulative >= 0', name='ck_mitra_unit_inventory_breakage_nonneg'),
    )


class MitraBillingCustomer(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'mitra_billing_customers'

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    customer_code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    address: Mapped[str | None] = mapped_column(String(500))
    email: Mapped[str | None] = mapped_column(String(254))

    __table_args__ = (
        Index('ix_mitra_billing_customers_owner_name', 'owner_user_id', 'name'),
        Index('ix_mitra_billing_customers_owner_code', 'owner_user_id', 'customer_code', unique=True),
    )


class MitraBillingPriorRollup(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Farm prior balance moved from source invoice onto a new collecting invoice."""

    __tablename__ = 'mitra_billing_prior_rollups'

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    farm_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farms.id', ondelete='RESTRICT'), nullable=False, index=True
    )
    source_unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='RESTRICT'), nullable=False
    )
    source_invoice_no: Mapped[str] = mapped_column(String(64), nullable=False)
    target_unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='RESTRICT'), nullable=False
    )
    target_invoice_no: Mapped[str] = mapped_column(String(64), nullable=False)
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            'source_unit_id',
            'source_invoice_no',
            name='uq_mitra_billing_prior_rollup_source',
        ),
        Index('ix_mitra_billing_prior_rollups_target', 'target_unit_id', 'target_invoice_no'),
    )


class MitraExpense(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'mitra_expenses'

    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='CASCADE'), nullable=False, index=True
    )
    expense_date: Mapped[date] = mapped_column(Date(), nullable=False)
    bill_no: Mapped[str | None] = mapped_column(String(64))
    flock_batch_ref: Mapped[str | None] = mapped_column(String(64))
    supplier: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    balance_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text())

    __table_args__ = (
        UniqueConstraint('unit_id', 'bill_no', name='uq_mitra_expense_bill'),
        Index('ix_mitra_expenses_unit_date', 'unit_id', 'expense_date'),
        CheckConstraint('amount_inr > 0', name='ck_mitra_expense_amount_pos'),
        CheckConstraint('paid_inr >= 0', name='ck_mitra_expense_paid_nonneg'),
        CheckConstraint('balance_inr >= 0', name='ck_mitra_expense_balance_nonneg'),
    )


class MitraUnitBillingSettings(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'mitra_unit_billing_settings'

    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey('mitra_farm_units.id', ondelete='CASCADE'),
        nullable=False,
        unique=True,
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    is_gst_registered: Mapped[bool] = mapped_column(nullable=False, server_default='false')
    seller_gstin: Mapped[str | None] = mapped_column(String(15))
    seller_legal_name: Mapped[str | None] = mapped_column(String(200))
    seller_state_code: Mapped[str | None] = mapped_column(String(2))
    default_place_of_supply_state: Mapped[str | None] = mapped_column(String(2))
    invoice_series_prefix: Mapped[str | None] = mapped_column(String(20))
    late_payment_interest_pct_annual: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default='0'
    )
    default_gst_rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))

    __table_args__ = (
        CheckConstraint(
            'late_payment_interest_pct_annual >= 0 AND late_payment_interest_pct_annual <= 100',
            name='ck_mitra_billing_settings_interest',
        ),
    )


class MitraGstRateSlab(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'mitra_gst_rate_slabs'

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    hsn_sac: Mapped[str] = mapped_column(String(12), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    gst_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date())
    is_active: Mapped[bool] = mapped_column(nullable=False, server_default='true')
    notes: Mapped[str | None] = mapped_column(Text())

    __table_args__ = (
        UniqueConstraint('owner_user_id', 'hsn_sac', name='uq_mitra_gst_slab_owner_hsn'),
        CheckConstraint('gst_rate_pct >= 0 AND gst_rate_pct <= 100', name='ck_mitra_gst_slab_rate'),
    )


class MitraFeedFormula(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Feed formula of one shed (raw materials + medicines) and its feed cost per kg.

    A = raw_kg, B = medicine_kg, C = raw_value_inr, D = medicine_value_inr.
    total_kg = A + B, total_value_inr = C + D, rate_per_kg_inr = (C + D) / (A + B).
    A formula applies from ``effective_from`` until the next one for the same shed.
    """

    __tablename__ = 'mitra_feed_formulas'

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='CASCADE'), nullable=False, index=True
    )
    effective_from: Mapped[date] = mapped_column(Date(), nullable=False)
    name: Mapped[str | None] = mapped_column(String(120))
    raw_materials: Mapped[list] = mapped_column(JSONB, nullable=False)
    medicines: Mapped[list] = mapped_column(JSONB, nullable=False)
    raw_kg: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    medicine_kg: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    raw_value_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    medicine_value_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_kg: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    total_value_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    rate_per_kg_inr: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)

    __table_args__ = (
        UniqueConstraint('unit_id', 'effective_from', name='uq_mitra_feed_formula_unit_date'),
        CheckConstraint('total_kg > 0', name='ck_mitra_feed_formula_total_kg_pos'),
        CheckConstraint('total_value_inr >= 0', name='ck_mitra_feed_formula_value_nonneg'),
        CheckConstraint('rate_per_kg_inr >= 0', name='ck_mitra_feed_formula_rate_nonneg'),
    )


class MitraWorker(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A person the farm pays a monthly salary. ``unit_id`` is the shed they mostly work in."""

    __tablename__ = 'mitra_workers'

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    farm_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_farms.id', ondelete='CASCADE'), nullable=False, index=True
    )
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('mitra_farm_units.id', ondelete='SET NULL')
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(16))
    role: Mapped[str | None] = mapped_column(String(80))
    monthly_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    join_date: Mapped[date] = mapped_column(Date(), nullable=False)
    left_date: Mapped[date | None] = mapped_column(Date())

    __table_args__ = (CheckConstraint('monthly_salary > 0', name='ck_mitra_worker_salary_pos'),)


class MitraSalary(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One worker's salary for one month. ``month`` is the 1st of that month.

    earned = base_salary x days_paid / days in month
    net_payable = earned + bonus - deduction - advance_deducted
    """

    __tablename__ = 'mitra_salaries'

    worker_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_workers.id', ondelete='CASCADE'), nullable=False, index=True
    )
    month: Mapped[date] = mapped_column(Date(), nullable=False)
    base_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    days_paid: Mapped[Decimal] = mapped_column(Numeric(4, 1), nullable=False)
    earned_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    bonus_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    deduction_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    advance_deducted_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    net_payable_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        UniqueConstraint('worker_id', 'month', name='uq_mitra_salary_worker_month'),
        CheckConstraint('net_payable_inr >= 0', name='ck_mitra_salary_net_nonneg'),
    )


class MitraSalaryPayment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Money handed to a worker. ``salary_id`` is null for an advance."""

    __tablename__ = 'mitra_salary_payments'

    worker_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('mitra_workers.id', ondelete='CASCADE'), nullable=False, index=True
    )
    salary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('mitra_salaries.id', ondelete='CASCADE'), index=True
    )
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_on: Mapped[date] = mapped_column(Date(), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (CheckConstraint('amount_inr > 0', name='ck_mitra_salary_payment_pos'),)
