"""platform subscription billing tables

Revision ID: p4l8t0f72b03
Revises: n3d5e8f41a02
Create Date: 2026-11-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'p4l8t0f72b03'
down_revision: str | Sequence[str] | None = 'n3d5e8f41a02'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'platform_plans',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('price_paise', sa.Integer(), nullable=False),
        sa.Column('interval', sa.String(length=16), nullable=False),
        sa.Column('trial_days', sa.Integer(), server_default='0', nullable=False),
        sa.Column('features', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('gateway_plan_id', sa.String(length=120), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("interval IN ('month','year')", name=op.f('ck_platform_plans_interval')),
        sa.CheckConstraint('price_paise >= 0', name=op.f('ck_platform_plans_price')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_plans')),
        sa.UniqueConstraint('code', 'version', name=op.f('uq_platform_plans_code_version')),
    )

    op.create_table(
        'platform_coupons',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('percent_off', sa.Integer(), nullable=True),
        sa.Column('amount_off_paise', sa.Integer(), nullable=True),
        sa.Column('max_redemptions', sa.Integer(), nullable=True),
        sa.Column('redemption_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('valid_from', sa.DateTime(timezone=True), nullable=True),
        sa.Column('valid_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_by_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['created_by_id'], ['users.id'], name=op.f('fk_platform_coupons_created_by_id_users'), ondelete='SET NULL'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_coupons')),
        sa.UniqueConstraint('code', name=op.f('uq_platform_coupons_code')),
    )

    op.create_table(
        'platform_billing_settings',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('key', sa.String(length=120), nullable=False),
        sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_billing_settings')),
        sa.UniqueConstraint('key', name=op.f('uq_platform_billing_settings_key')),
    )

    op.create_table(
        'platform_subscriptions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('plan_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('renewal_mode', sa.String(length=16), server_default='manual', nullable=False),
        sa.Column('current_period_start', sa.DateTime(timezone=True), nullable=True),
        sa.Column('current_period_end', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancel_at_period_end', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('gateway_subscription_id', sa.String(length=120), nullable=True),
        sa.Column('mandate_status', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['plan_id'], ['platform_plans.id'], name=op.f('fk_platform_subscriptions_plan_id_platform_plans'), ondelete='RESTRICT'
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], name=op.f('fk_platform_subscriptions_user_id_users'), ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_subscriptions')),
        sa.UniqueConstraint('gateway_subscription_id', name=op.f('uq_platform_subscriptions_gateway')),
    )
    op.create_index(op.f('ix_platform_subscriptions_status'), 'platform_subscriptions', ['status'], unique=False)
    op.create_index(op.f('ix_platform_subscriptions_user_id'), 'platform_subscriptions', ['user_id'], unique=False)
    op.create_index('ix_platform_subscriptions_period_end', 'platform_subscriptions', ['current_period_end'], unique=False)

    op.create_table(
        'platform_orders',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('plan_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('subtotal_paise', sa.Integer(), nullable=False),
        sa.Column('discount_paise', sa.Integer(), server_default='0', nullable=False),
        sa.Column('tax_paise', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_paise', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), server_default='INR', nullable=False),
        sa.Column('renewal_mode', sa.String(length=16), server_default='manual', nullable=False),
        sa.Column('coupon_id', sa.Uuid(), nullable=True),
        sa.Column('idempotency_key', sa.String(length=64), nullable=False),
        sa.Column('gateway_order_id', sa.String(length=120), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('failure_code', sa.String(length=64), nullable=True),
        sa.Column('user_message', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['coupon_id'], ['platform_coupons.id'], name=op.f('fk_platform_orders_coupon_id_platform_coupons')
        ),
        sa.ForeignKeyConstraint(
            ['plan_id'], ['platform_plans.id'], name=op.f('fk_platform_orders_plan_id_platform_plans'), ondelete='RESTRICT'
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], name=op.f('fk_platform_orders_user_id_users'), ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_orders')),
        sa.UniqueConstraint('idempotency_key', name=op.f('uq_platform_orders_idempotency')),
    )
    op.create_index(op.f('ix_platform_orders_status'), 'platform_orders', ['status'], unique=False)
    op.create_index(op.f('ix_platform_orders_user_id'), 'platform_orders', ['user_id'], unique=False)
    op.create_index('ix_platform_orders_user_status', 'platform_orders', ['user_id', 'status'], unique=False)

    op.create_table(
        'platform_payments',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('order_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('amount_paise', sa.Integer(), nullable=False),
        sa.Column('gateway_payment_id', sa.String(length=120), nullable=True),
        sa.Column('failure_code', sa.String(length=64), nullable=True),
        sa.Column('user_message', sa.String(length=255), nullable=False),
        sa.Column('gateway_error_raw', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['order_id'], ['platform_orders.id'], name=op.f('fk_platform_payments_order_id_platform_orders'), ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], name=op.f('fk_platform_payments_user_id_users'), ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_payments')),
        sa.UniqueConstraint('gateway_payment_id', name=op.f('uq_platform_payments_gateway')),
    )
    op.create_index(op.f('ix_platform_payments_status'), 'platform_payments', ['status'], unique=False)
    op.create_index(op.f('ix_platform_payments_user_id'), 'platform_payments', ['user_id'], unique=False)

    op.create_table(
        'platform_refund_requests',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('payment_id', sa.Uuid(), nullable=False),
        sa.Column('requested_by_id', sa.Uuid(), nullable=False),
        sa.Column('amount_paise', sa.Integer(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('approved_by_id', sa.Uuid(), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('assigned_executor_id', sa.Uuid(), nullable=True),
        sa.Column('approval_valid_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('approval_note', sa.Text(), nullable=True),
        sa.Column('rejected_by_id', sa.Uuid(), nullable=True),
        sa.Column('rejection_reason', sa.Text(), nullable=True),
        sa.Column('executed_by_id', sa.Uuid(), nullable=True),
        sa.Column('executed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['payment_id'], ['platform_payments.id'], name=op.f('fk_platform_refund_requests_payment_id_platform_payments'), ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['requested_by_id'], ['users.id'], name=op.f('fk_platform_refund_requests_requested_by_id_users'), ondelete='SET NULL'
        ),
        sa.ForeignKeyConstraint(
            ['approved_by_id'], ['users.id'], name=op.f('fk_platform_refund_requests_approved_by_id_users'), ondelete='SET NULL'
        ),
        sa.ForeignKeyConstraint(
            ['assigned_executor_id'], ['users.id'], name=op.f('fk_platform_refund_requests_assigned_executor_id_users'), ondelete='SET NULL'
        ),
        sa.ForeignKeyConstraint(
            ['rejected_by_id'], ['users.id'], name=op.f('fk_platform_refund_requests_rejected_by_id_users'), ondelete='SET NULL'
        ),
        sa.ForeignKeyConstraint(
            ['executed_by_id'], ['users.id'], name=op.f('fk_platform_refund_requests_executed_by_id_users'), ondelete='SET NULL'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_refund_requests')),
    )
    op.create_index(op.f('ix_platform_refund_requests_payment_id'), 'platform_refund_requests', ['payment_id'], unique=False)
    op.create_index(op.f('ix_platform_refund_requests_status'), 'platform_refund_requests', ['status'], unique=False)

    op.create_table(
        'platform_refunds',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('payment_id', sa.Uuid(), nullable=False),
        sa.Column('refund_request_id', sa.Uuid(), nullable=False),
        sa.Column('amount_paise', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('gateway_refund_id', sa.String(length=120), nullable=True),
        sa.Column('executed_by_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['payment_id'], ['platform_payments.id'], name=op.f('fk_platform_refunds_payment_id_platform_payments'), ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['refund_request_id'],
            ['platform_refund_requests.id'],
            name=op.f('fk_platform_refunds_refund_request_id_platform_refund_requests'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['executed_by_id'], ['users.id'], name=op.f('fk_platform_refunds_executed_by_id_users'), ondelete='SET NULL'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_refunds')),
        sa.UniqueConstraint('gateway_refund_id', name=op.f('uq_platform_refunds_gateway')),
    )

    op.create_table(
        'platform_webhook_events',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('event_id', sa.String(length=120), nullable=False),
        sa.Column('provider', sa.String(length=32), server_default='razorpay', nullable=False),
        sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('status', sa.String(length=32), server_default='pending', nullable=False),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_webhook_events')),
        sa.UniqueConstraint('event_id', name=op.f('uq_platform_webhook_events_event')),
    )

    op.create_table(
        'platform_user_checkout_discounts',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('percent_off', sa.Integer(), server_default='0', nullable=False),
        sa.Column('valid_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('created_by_id', sa.Uuid(), nullable=True),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('consumed_order_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['consumed_order_id'], ['platform_orders.id'], name=op.f('fk_platform_user_checkout_discounts_consumed_order_id_platform_orders')
        ),
        sa.ForeignKeyConstraint(
            ['created_by_id'], ['users.id'], name=op.f('fk_platform_user_checkout_discounts_created_by_id_users'), ondelete='SET NULL'
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], name=op.f('fk_platform_user_checkout_discounts_user_id_users'), ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_user_checkout_discounts')),
    )
    op.create_index(
        op.f('ix_platform_user_checkout_discounts_user_id'), 'platform_user_checkout_discounts', ['user_id'], unique=False
    )

    op.create_table(
        'platform_checkout_leads',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('event_type', sa.String(length=48), nullable=False),
        sa.Column('plan_id', sa.Uuid(), nullable=True),
        sa.Column('order_id', sa.Uuid(), nullable=True),
        sa.Column('detail_message', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['order_id'], ['platform_orders.id'], name=op.f('fk_platform_checkout_leads_order_id_platform_orders')
        ),
        sa.ForeignKeyConstraint(
            ['plan_id'], ['platform_plans.id'], name=op.f('fk_platform_checkout_leads_plan_id_platform_plans')
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], name=op.f('fk_platform_checkout_leads_user_id_users'), ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_checkout_leads')),
    )
    op.create_index(op.f('ix_platform_checkout_leads_user_id'), 'platform_checkout_leads', ['user_id'], unique=False)

    op.create_table(
        'platform_invoices',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('payment_id', sa.Uuid(), nullable=False),
        sa.Column('invoice_number', sa.String(length=64), nullable=False),
        sa.Column('taxable_value_inr', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('gst_rate_pct', sa.Numeric(precision=5, scale=2), server_default='0', nullable=False),
        sa.Column('pdf_path', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['payment_id'], ['platform_payments.id'], name=op.f('fk_platform_invoices_payment_id_platform_payments'), ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], name=op.f('fk_platform_invoices_user_id_users'), ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_invoices')),
        sa.UniqueConstraint('invoice_number', name=op.f('uq_platform_invoices_invoice_number')),
    )
    op.create_index(op.f('ix_platform_invoices_user_id'), 'platform_invoices', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_platform_invoices_user_id'), table_name='platform_invoices')
    op.drop_table('platform_invoices')
    op.drop_index(op.f('ix_platform_checkout_leads_user_id'), table_name='platform_checkout_leads')
    op.drop_table('platform_checkout_leads')
    op.drop_index(op.f('ix_platform_user_checkout_discounts_user_id'), table_name='platform_user_checkout_discounts')
    op.drop_table('platform_user_checkout_discounts')
    op.drop_table('platform_webhook_events')
    op.drop_table('platform_refunds')
    op.drop_index(op.f('ix_platform_refund_requests_status'), table_name='platform_refund_requests')
    op.drop_index(op.f('ix_platform_refund_requests_payment_id'), table_name='platform_refund_requests')
    op.drop_table('platform_refund_requests')
    op.drop_index(op.f('ix_platform_payments_user_id'), table_name='platform_payments')
    op.drop_index(op.f('ix_platform_payments_status'), table_name='platform_payments')
    op.drop_table('platform_payments')
    op.drop_index('ix_platform_orders_user_status', table_name='platform_orders')
    op.drop_index(op.f('ix_platform_orders_user_id'), table_name='platform_orders')
    op.drop_index(op.f('ix_platform_orders_status'), table_name='platform_orders')
    op.drop_table('platform_orders')
    op.drop_index('ix_platform_subscriptions_period_end', table_name='platform_subscriptions')
    op.drop_index(op.f('ix_platform_subscriptions_user_id'), table_name='platform_subscriptions')
    op.drop_index(op.f('ix_platform_subscriptions_status'), table_name='platform_subscriptions')
    op.drop_table('platform_subscriptions')
    op.drop_table('platform_billing_settings')
    op.drop_table('platform_coupons')
    op.drop_table('platform_plans')