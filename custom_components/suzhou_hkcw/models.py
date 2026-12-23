"""Pure data models and formatting helpers for Suzhou HKCW."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any


def to_decimal(value: Any) -> Decimal:
    """Convert an API scalar to Decimal."""
    if value in (None, ""):
        return Decimal(0)
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(0)


@dataclass(frozen=True, slots=True)
class AccountInfo:
    """One household account."""

    account_id: str
    account_no: str
    address: str
    is_default: bool = False

    @property
    def key(self) -> str:
        """Return a stable key used by entities."""
        return self.account_id or self.account_no


@dataclass(frozen=True, slots=True)
class AnnualUsage:
    """Current-year usage and tier allocation."""

    total: Decimal
    first: Decimal
    second: Decimal
    third: Decimal
    current_usage: Decimal = Decimal(0)
    current_charges: Decimal = Decimal(0)

    @property
    def stage(self) -> int:
        """Return the current tier."""
        if self.third > 0:
            return 3
        if self.second > 0:
            return 2
        return 1


@dataclass(frozen=True, slots=True)
class Bill:
    """A historical bill row."""

    month: str
    amount: Any
    meter_no: str
    fee_id: str


@dataclass(frozen=True, slots=True)
class MeterReading:
    """A historical water volume row."""

    month: str
    usage: Any
    meter_no: str


@dataclass(frozen=True, slots=True)
class DueBill:
    """One unpaid bill returned by the payment endpoint."""

    fee_id: str
    month: str
    meter_no: str
    usage: Decimal
    meter_amount: Decimal
    previous_balance: Decimal
    current_balance: Decimal
    late_fee: Decimal
    payable: Decimal


@dataclass(frozen=True, slots=True)
class AccountDue:
    """Current unpaid bills for one account."""

    bills: tuple[DueBill, ...] = ()

    @property
    def total_payable(self) -> Decimal:
        """Return the total payable amount used by the payment page."""
        return sum((bill.payable for bill in self.bills), Decimal(0))

    @property
    def total_late_fee(self) -> Decimal:
        """Return total late fees included in the unpaid bills."""
        return sum((bill.late_fee for bill in self.bills), Decimal(0))

    @property
    def has_arrears(self) -> bool:
        """Return whether any payment is due."""
        return self.total_payable > 0


@dataclass(frozen=True, slots=True)
class UsagePeriod:
    """A bill and water volume paired by billing month."""

    month: str
    usage: Decimal
    amount: Decimal

    @property
    def unit_price(self) -> Decimal | None:
        """Calculate the average price per cubic metre."""
        if self.usage <= 0:
            return None
        return (self.amount / self.usage).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class AccountSnapshot:
    """Everything exposed for one water account."""

    account: AccountInfo
    annual: AnnualUsage
    periods: tuple[UsagePeriod, ...]
    archived_periods: tuple[UsagePeriod, ...] = ()
    due: AccountDue = field(default_factory=AccountDue)

    @property
    def last_period(self) -> UsagePeriod | None:
        """Return the newest paired billing period."""
        return self.periods[0] if self.periods else None

    @property
    def history_periods(self) -> tuple[UsagePeriod, ...]:
        """Return the retained locally archived billing history."""
        return self.archived_periods or self.periods

    @property
    def history_text(self) -> str | None:
        """Return the compact recent-history description."""
        if not self.periods:
            return None
        lines = [f"最近一年（{len(self.periods)}期）用水概述："]
        lines.extend(_format_period(period) for period in self.periods)
        return "\n".join(lines)

    @property
    def recent_year_total_usage(self) -> Decimal:
        """Return total usage across the retained billing periods."""
        return sum((period.usage for period in self.periods), Decimal(0))

    @property
    def recent_year_total_cost(self) -> Decimal:
        """Return total charges across the retained billing periods."""
        return sum((period.amount for period in self.periods), Decimal(0))

    def total_cost_for_year(self, year: int) -> Decimal:
        """Return retained-period charges whose billing month is in a year."""
        year_prefix = str(year)
        return sum(
            (
                period.amount
                for period in self.periods
                if len(period.month) >= 4 and period.month[:4] == year_prefix
            ),
            Decimal(0),
        )


def build_usage_periods(
    bills: list[Bill],
    readings: list[MeterReading],
    *,
    limit: int = 6,
) -> tuple[UsagePeriod, ...]:
    """Aggregate meters and pair bills with volumes by billing month."""
    bill_amounts: dict[str, Decimal] = {}
    seen_bills: set[tuple[str, str, str]] = set()
    for bill in bills:
        bill_key = (bill.month, bill.meter_no, bill.fee_id)
        if bill_key in seen_bills:
            continue
        seen_bills.add(bill_key)
        bill_amounts[bill.month] = bill_amounts.get(bill.month, Decimal(0)) + to_decimal(
            bill.amount
        )

    water_volumes: dict[str, Decimal] = {}
    seen_readings: set[tuple[str, str]] = set()
    for reading in readings:
        reading_key = (reading.month, reading.meter_no)
        if reading_key in seen_readings:
            continue
        seen_readings.add(reading_key)
        water_volumes[reading.month] = water_volumes.get(reading.month, Decimal(0)) + to_decimal(
            reading.usage
        )

    common_months = sorted(bill_amounts.keys() & water_volumes.keys(), reverse=True)
    return tuple(
        UsagePeriod(
            month=month,
            usage=water_volumes[month],
            amount=bill_amounts[month],
        )
        for month in common_months[:limit]
    )


def build_due_summary(records: Iterable[Any]) -> AccountDue:
    """Parse unpaid bill records returned by loadWaterFee."""
    bills: list[DueBill] = []
    seen_fee_ids: set[str] = set()
    for raw in records:
        if not isinstance(raw, Mapping):
            continue
        fee_id = str(raw.get("feeId") or "").strip()
        if fee_id:
            if fee_id in seen_fee_ids:
                continue
            seen_fee_ids.add(fee_id)
        bills.append(
            DueBill(
                fee_id=fee_id,
                month=str(raw.get("mon") or "").strip(),
                meter_no=str(raw.get("meterNo") or "").strip(),
                usage=to_decimal(raw.get("ysl")),
                meter_amount=to_decimal(raw.get("cbje")),
                previous_balance=to_decimal(raw.get("scye")),
                current_balance=to_decimal(raw.get("bcye")),
                late_fee=to_decimal(raw.get("znj")),
                payable=to_decimal(raw.get("payJe")),
            )
        )
    return AccountDue(tuple(bills))


def merge_usage_periods(
    archived: Iterable[UsagePeriod],
    current: Iterable[UsagePeriod],
    *,
    limit: int | None = None,
) -> tuple[UsagePeriod, ...]:
    """Merge newer API data and retain the newest archive periods within limit."""
    by_month = {period.month: period for period in archived}
    by_month.update({period.month: period for period in current})
    periods = sorted(
        by_month.values(),
        key=lambda period: period.month,
        reverse=True,
    )
    if limit is not None:
        periods = periods[: max(limit, 0)]
    return tuple(periods)


def serialize_history(
    archive: Mapping[str, Iterable[UsagePeriod]],
) -> dict[str, Any]:
    """Convert a billing archive to JSON-safe data for Home Assistant Store."""
    return {
        "accounts": {
            account_no: {
                period.month: {
                    "usage": format(period.usage, "f"),
                    "amount": format(period.amount, "f"),
                }
                for period in sorted(periods, key=lambda item: item.month, reverse=True)
            }
            for account_no, periods in archive.items()
        }
    }


def deserialize_history(
    raw: Any,
    *,
    limit: int | None = None,
) -> dict[str, tuple[UsagePeriod, ...]]:
    """Validate and restore a billing archive, optionally enforcing a limit."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("accounts"), Mapping):
        return {}

    archive: dict[str, tuple[UsagePeriod, ...]] = {}
    for account_no, raw_periods in raw["accounts"].items():
        if not isinstance(account_no, str) or not isinstance(raw_periods, Mapping):
            continue
        periods: list[UsagePeriod] = []
        for month, values in raw_periods.items():
            if (
                not isinstance(month, str)
                or len(month) != 6
                or not month.isdigit()
                or not isinstance(values, Mapping)
            ):
                continue
            usage = _stored_decimal(values.get("usage"))
            amount = _stored_decimal(values.get("amount"))
            if usage is None or amount is None:
                continue
            periods.append(UsagePeriod(month=month, usage=usage, amount=amount))
        ordered_periods = sorted(
            periods,
            key=lambda item: item.month,
            reverse=True,
        )
        if limit is not None:
            ordered_periods = ordered_periods[: max(limit, 0)]
        if ordered_periods:
            archive[account_no] = tuple(ordered_periods)
    return archive


def _format_period(period: UsagePeriod) -> str:
    unit_price = period.unit_price
    price_text = "无法计算" if unit_price is None else _short_decimal(unit_price)
    return (
        f"{period.month}：{price_text} × {_short_decimal(period.usage)}m³ "
        f"= ￥{_short_decimal(period.amount, places=2)}"
    )


def _short_decimal(value: Decimal, *, places: int | None = None) -> str:
    if places is not None:
        return f"{value:.{places}f}"
    if value == value.to_integral():
        return str(int(value))
    return format(value.normalize(), "f")


def _stored_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result if result.is_finite() else None
