"""Farm workers, monthly salary, advances, and the farm spend summary.

Every write locks the worker row first, so two taps cannot pay the same balance twice.
"""

from __future__ import annotations

import calendar
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import structlog
from sqlalchemy import func, select

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.db.models.mitra import (
    MitraExpense,
    MitraFarmUnit,
    MitraSalary,
    MitraSalaryPayment,
    MitraWorker,
)
from app.modules.mitra.billing_schemas import ExpenseResponse
from app.modules.mitra.salary_schemas import (
    CategoryTotal,
    FarmExpenseItem,
    FarmSpendResponse,
    PaymentCreate,
    PaymentListResponse,
    PaymentOut,
    PayrollResponse,
    PayrollRow,
    SalaryOut,
    SalaryUpsert,
    WorkerCreate,
    WorkerOut,
    WorkerUpdate,
)

log = structlog.get_logger()

ZERO = Decimal('0.00')


def _bad(message: str, code: str) -> AppError:
    return AppError(message, code=f'mitra_salary_{code}')


def parse_month(value: str) -> date:
    try:
        year, month = value.split('-')
        return date(int(year), int(month), 1)
    except ValueError:
        raise _bad('Month must be YYYY-MM', 'month_invalid') from None


def payable_days(join: date, left: date | None, month: date) -> int:
    """Calendar days of ``month`` on which the worker was employed."""
    last = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    start = max(join, month)
    end = min(left or last, last)
    return max(0, (end - start).days + 1)


def earned_salary(base: Decimal, days_paid: Decimal, month: date) -> Decimal:
    days = calendar.monthrange(month.year, month.month)[1]
    return (base * days_paid / days).quantize(Decimal('0.01'), ROUND_HALF_UP)


class MitraSalaryMixin:
    # --- lookups ---------------------------------------------------------

    async def _require_worker(
        self, owner: uuid.UUID, farm_id: uuid.UUID, worker_id: uuid.UUID
    ) -> MitraWorker:
        """Fetch and row-lock a worker of this owner's farm."""
        await self._require_farm(owner, farm_id)
        stmt = (
            select(MitraWorker)
            .where(
                MitraWorker.id == worker_id,
                MitraWorker.farm_id == farm_id,
                MitraWorker.owner_user_id == owner,
            )
            .with_for_update()
        )
        worker = (await self._db.execute(stmt)).scalar_one_or_none()
        if worker is None:
            raise NotFoundError('Worker not found', code='mitra_worker_not_found')
        return worker

    async def _salaries(self, worker_id: uuid.UUID) -> list[MitraSalary]:
        stmt = select(MitraSalary).where(MitraSalary.worker_id == worker_id).order_by(MitraSalary.month)
        return list((await self._db.execute(stmt)).scalars().all())

    async def _payments(self, worker_id: uuid.UUID) -> list[MitraSalaryPayment]:
        stmt = (
            select(MitraSalaryPayment)
            .where(MitraSalaryPayment.worker_id == worker_id)
            .order_by(MitraSalaryPayment.paid_on.desc(), MitraSalaryPayment.created_at.desc())
        )
        return list((await self._db.execute(stmt)).scalars().all())

    @staticmethod
    def _advance_outstanding(salaries: list[MitraSalary], payments: list[MitraSalaryPayment]) -> Decimal:
        given = sum((p.amount_inr for p in payments if p.salary_id is None), ZERO)
        return given - sum((s.advance_deducted_inr for s in salaries), ZERO)

    @staticmethod
    def _salary_out(salary: MitraSalary, payments: list[MitraSalaryPayment]) -> SalaryOut:
        paid = sum((p.amount_inr for p in payments if p.salary_id == salary.id), ZERO)
        balance = salary.net_payable_inr - paid
        status = 'paid' if balance <= 0 else ('partial' if paid > 0 else 'unpaid')
        return SalaryOut.model_validate(salary).model_copy(
            update={'paid_inr': paid, 'balance_inr': balance, 'status': status}
        )

    async def _shed_names(self, farm_id: uuid.UUID) -> dict[uuid.UUID, str]:
        return {u.id: u.name for u in await self._repo.list_units_for_farm(farm_id)}

    async def _check_shed(self, farm_id: uuid.UUID, unit_id: uuid.UUID | None) -> None:
        if unit_id is not None and unit_id not in await self._shed_names(farm_id):
            raise _bad('That shed is not on this farm', 'shed_invalid')

    async def _worker_out(self, worker: MitraWorker) -> WorkerOut:
        names = await self._shed_names(worker.farm_id)
        return WorkerOut.model_validate(worker).model_copy(update={'unit_name': names.get(worker.unit_id)})

    # --- workers ---------------------------------------------------------

    async def create_worker(self, owner: uuid.UUID, farm_id: uuid.UUID, payload: WorkerCreate) -> WorkerOut:
        await self._require_farm(owner, farm_id)
        await self._check_shed(farm_id, payload.unit_id)
        if payload.left_date and payload.left_date < payload.join_date:
            raise _bad('Leaving date cannot be before joining date', 'dates_invalid')
        data = payload.model_dump()
        data['phone'] = data['phone'] or None
        data['role'] = data['role'] or None
        worker = MitraWorker(owner_user_id=owner, farm_id=farm_id, **data)
        self._db.add(worker)
        await self._db.commit()
        await self._db.refresh(worker)
        log.info('mitra_worker_created', user_id=str(owner), worker_id=str(worker.id))
        return await self._worker_out(worker)

    async def update_worker(
        self, owner: uuid.UUID, farm_id: uuid.UUID, worker_id: uuid.UUID, payload: WorkerUpdate
    ) -> WorkerOut:
        worker = await self._require_worker(owner, farm_id, worker_id)
        data = payload.model_dump(exclude_unset=True)
        for key in ('name', 'monthly_salary', 'join_date'):  # required: null means "unchanged"
            if data.get(key) is None:
                data.pop(key, None)
        for key in ('phone', 'role'):
            if key in data:
                data[key] = data[key] or None
        if data.get('unit_id') is not None and data['unit_id'] != worker.unit_id:
            await self._check_shed(farm_id, data['unit_id'])
        join = data.get('join_date', worker.join_date)
        left = data.get('left_date', worker.left_date)
        if left and left < join:
            raise _bad('Leaving date cannot be before joining date', 'dates_invalid')
        # Existing salaries and payments must still fall inside the employment period.
        for salary in await self._salaries(worker.id):
            if salary.days_paid > payable_days(join, left, salary.month):
                raise ConflictError(
                    f'Salary for {salary.month:%b %Y} counts more days than these dates allow; '
                    'change that salary first',
                    code='mitra_worker_dates_conflict',
                )
        if any(p.paid_on < join for p in await self._payments(worker.id)):
            raise ConflictError(
                'There are payments before this joining date', code='mitra_worker_dates_conflict'
            )
        for key, value in data.items():
            setattr(worker, key, value)
        await self._db.commit()
        await self._db.refresh(worker)
        return await self._worker_out(worker)

    async def delete_worker(self, owner: uuid.UUID, farm_id: uuid.UUID, worker_id: uuid.UUID) -> None:
        worker = await self._require_worker(owner, farm_id, worker_id)
        if await self._salaries(worker.id) or await self._payments(worker.id):
            raise ConflictError(
                'This worker has salary history. Set a leaving date instead of deleting.',
                code='mitra_worker_has_history',
            )
        await self._db.delete(worker)
        await self._db.commit()

    # --- payroll ---------------------------------------------------------

    async def payroll(self, owner: uuid.UUID, farm_id: uuid.UUID, month_key: str) -> PayrollResponse:
        await self._require_farm(owner, farm_id)
        month = parse_month(month_key)
        names = await self._shed_names(farm_id)
        stmt = (
            select(MitraWorker)
            .where(MitraWorker.farm_id == farm_id, MitraWorker.owner_user_id == owner)
            .order_by(MitraWorker.name, MitraWorker.created_at)
        )
        rows: list[PayrollRow] = []
        for worker in (await self._db.execute(stmt)).scalars().all():
            salaries = await self._salaries(worker.id)
            payments = await self._payments(worker.id)
            salary = next((s for s in salaries if s.month == month), None)
            rows.append(
                PayrollRow(
                    worker=WorkerOut.model_validate(worker).model_copy(
                        update={'unit_name': names.get(worker.unit_id)}
                    ),
                    salary=self._salary_out(salary, payments) if salary else None,
                    payable_days=payable_days(worker.join_date, worker.left_date, month),
                    advance_outstanding_inr=self._advance_outstanding(salaries, payments),
                )
            )
        done = [r.salary for r in rows if r.salary]
        return PayrollResponse(
            month=month_key,
            days_in_month=calendar.monthrange(month.year, month.month)[1],
            rows=rows,
            total_net_inr=sum((s.net_payable_inr for s in done), ZERO),
            total_paid_inr=sum((s.paid_inr for s in done), ZERO),
            total_balance_inr=sum((s.balance_inr for s in done), ZERO),
            total_advance_outstanding_inr=sum((r.advance_outstanding_inr for r in rows), ZERO),
        )

    async def save_salary(
        self,
        owner: uuid.UUID,
        farm_id: uuid.UUID,
        worker_id: uuid.UUID,
        month_key: str,
        payload: SalaryUpsert,
    ) -> SalaryOut:
        worker = await self._require_worker(owner, farm_id, worker_id)
        month = parse_month(month_key)
        if month > date.today().replace(day=1):
            raise _bad('Salary cannot be made for a future month', 'month_future')
        allowed = payable_days(worker.join_date, worker.left_date, month)
        if allowed == 0:
            raise _bad('This worker was not employed in that month', 'not_employed')
        salaries = await self._salaries(worker.id)
        payments = await self._payments(worker.id)
        row = next((s for s in salaries if s.month == month), None)

        days = payload.days_paid if payload.days_paid is not None else Decimal(allowed)
        if days > allowed:
            raise _bad(f'Days paid cannot be more than {allowed} for this month', 'days_invalid')
        # The base is fixed when the salary is first made, so a later raise leaves old months alone.
        base = payload.base_salary or (row.base_salary if row else worker.monthly_salary)
        earned = earned_salary(base, days, month)

        others = [s for s in salaries if s is not row]
        outstanding = self._advance_outstanding(others, payments)
        if payload.advance_deducted_inr > outstanding:
            raise _bad(f'Advance to deduct cannot be more than Rs {outstanding} still due', 'advance_invalid')
        net = earned + payload.bonus_inr - payload.deduction_inr - payload.advance_deducted_inr
        if net < 0:
            raise _bad('Deductions are more than the salary', 'net_negative')
        paid = sum((p.amount_inr for p in payments if row and p.salary_id == row.id), ZERO)
        if net < paid:
            raise ConflictError(
                f'Rs {paid} is already paid for this month. Delete a payment first.',
                code='mitra_salary_below_paid',
            )
        if row is None:
            row = MitraSalary(worker_id=worker.id, month=month)
            self._db.add(row)
        row.base_salary = base
        row.days_paid = days
        row.earned_inr = earned
        row.bonus_inr = payload.bonus_inr
        row.deduction_inr = payload.deduction_inr
        row.advance_deducted_inr = payload.advance_deducted_inr
        row.net_payable_inr = net
        row.note = payload.note or None
        await self._db.commit()
        await self._db.refresh(row)
        log.info('mitra_salary_saved', user_id=str(owner), worker_id=str(worker.id), month=month_key)
        return self._salary_out(row, payments)

    async def delete_salary(
        self, owner: uuid.UUID, farm_id: uuid.UUID, worker_id: uuid.UUID, month_key: str
    ) -> None:
        worker = await self._require_worker(owner, farm_id, worker_id)
        month = parse_month(month_key)
        row = next((s for s in await self._salaries(worker.id) if s.month == month), None)
        if row is None:
            raise NotFoundError('Salary not found', code='mitra_salary_not_found')
        if any(p.salary_id == row.id for p in await self._payments(worker.id)):
            raise ConflictError("Delete this month's payments first", code='mitra_salary_has_payments')
        await self._db.delete(row)
        await self._db.commit()

    # --- payments --------------------------------------------------------

    async def list_payments(
        self, owner: uuid.UUID, farm_id: uuid.UUID, worker_id: uuid.UUID
    ) -> PaymentListResponse:
        worker = await self._require_worker(owner, farm_id, worker_id)
        months = {s.id: f'{s.month:%Y-%m}' for s in await self._salaries(worker.id)}
        return PaymentListResponse(
            items=[
                PaymentOut.model_validate(p).model_copy(update={'month': months.get(p.salary_id)})
                for p in await self._payments(worker.id)
            ]
        )

    async def add_payment(
        self, owner: uuid.UUID, farm_id: uuid.UUID, worker_id: uuid.UUID, payload: PaymentCreate
    ) -> PaymentOut:
        worker = await self._require_worker(owner, farm_id, worker_id)
        if payload.paid_on > date.today():
            raise _bad('Payment date cannot be in the future', 'paid_on_future')
        if payload.paid_on < worker.join_date:
            raise _bad('Payment date is before the joining date', 'paid_on_early')
        salary_id = None
        if payload.kind == 'salary':
            if not payload.month:
                raise _bad('Choose the salary month', 'month_required')
            month = parse_month(payload.month)
            salary = next((s for s in await self._salaries(worker.id) if s.month == month), None)
            if salary is None:
                raise _bad('Make the salary for this month before paying it', 'not_generated')
            balance = self._salary_out(salary, await self._payments(worker.id)).balance_inr
            if payload.amount_inr > balance:
                raise _bad(f'Only Rs {balance} is left to pay for this month', 'overpay')
            salary_id = salary.id
        elif worker.left_date and worker.left_date < payload.paid_on:
            raise _bad('This worker has left; an advance cannot be given', 'worker_left')
        row = MitraSalaryPayment(
            worker_id=worker.id,
            salary_id=salary_id,
            amount_inr=payload.amount_inr,
            paid_on=payload.paid_on,
            mode=payload.mode,
            reference=payload.reference or None,
            note=payload.note or None,
        )
        self._db.add(row)
        await self._db.commit()
        await self._db.refresh(row)
        log.info('mitra_salary_payment_added', user_id=str(owner), worker_id=str(worker.id))
        return PaymentOut.model_validate(row).model_copy(
            update={'month': payload.month if salary_id else None}
        )

    async def delete_payment(
        self, owner: uuid.UUID, farm_id: uuid.UUID, worker_id: uuid.UUID, payment_id: uuid.UUID
    ) -> None:
        worker = await self._require_worker(owner, farm_id, worker_id)
        payments = await self._payments(worker.id)
        row = next((p for p in payments if p.id == payment_id), None)
        if row is None:
            raise NotFoundError('Payment not found', code='mitra_salary_payment_not_found')
        if row.salary_id is None:
            rest = [p for p in payments if p.id != row.id]
            if self._advance_outstanding(await self._salaries(worker.id), rest) < 0:
                raise ConflictError(
                    'This advance is already cut from a salary. Change that salary first.',
                    code='mitra_salary_advance_used',
                )
        await self._db.delete(row)
        await self._db.commit()

    # --- farm spend ------------------------------------------------------

    async def farm_spend(
        self, owner: uuid.UUID, farm_id: uuid.UUID, *, from_date: date, to_date: date
    ) -> FarmSpendResponse:
        await self._require_farm(owner, farm_id)
        self._validate_date_range(from_date, to_date)
        # Trashed sheds included: the money was still spent.
        stmt = (
            select(MitraExpense, MitraFarmUnit.name, MitraFarmUnit.deleted_at)
            .join(MitraFarmUnit, MitraFarmUnit.id == MitraExpense.unit_id)
            .where(
                MitraFarmUnit.farm_id == farm_id,
                MitraExpense.expense_date >= from_date,
                MitraExpense.expense_date <= to_date,
            )
            .order_by(MitraExpense.expense_date.desc(), MitraExpense.created_at.desc())
        )
        items: list[FarmExpenseItem] = []
        categories: dict[str, Decimal] = {}
        for row, unit_name, deleted_at in (await self._db.execute(stmt)).all():
            base = ExpenseResponse.model_validate(row).model_dump()
            items.append(FarmExpenseItem(**base, unit_name=unit_name, editable=deleted_at is None))
            categories[row.category] = categories.get(row.category, ZERO) + row.amount_inr

        paid_stmt = (
            select(MitraSalaryPayment.salary_id.is_(None), func.sum(MitraSalaryPayment.amount_inr))
            .join(MitraWorker, MitraWorker.id == MitraSalaryPayment.worker_id)
            .where(
                MitraWorker.farm_id == farm_id,
                MitraSalaryPayment.paid_on >= from_date,
                MitraSalaryPayment.paid_on <= to_date,
            )
            .group_by(MitraSalaryPayment.salary_id.is_(None))
        )
        paid = {bool(is_advance): total for is_advance, total in (await self._db.execute(paid_stmt)).all()}
        expenses_total = sum((i.amount_inr for i in items), ZERO)
        return FarmSpendResponse(
            from_date=from_date,
            to_date=to_date,
            expenses=items,
            by_category=[
                CategoryTotal(category=k, amount_inr=v)
                for k, v in sorted(categories.items(), key=lambda kv: -kv[1])
            ],
            expenses_total_inr=expenses_total,
            expenses_unpaid_inr=sum((i.balance_inr for i in items), ZERO),
            salary_paid_inr=paid.get(False, ZERO),
            advance_paid_inr=paid.get(True, ZERO),
            total_inr=expenses_total + paid.get(False, ZERO) + paid.get(True, ZERO),
        )
