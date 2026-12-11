"""Pure data models and formatting helpers for Suzhou HKCW."""

from __future__ import annotations

from dataclasses import dataclass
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

    @property
    def last_period(self) -> UsagePeriod | None:
        """Return the newest paired billing period."""
        return self.periods[0] if self.periods else None

    @property
    def history_text(self) -> str | None:
        """Return the compact recent-history description."""
        if not self.periods:
            return None
        lines = [f"最近一年（{len(self.periods)}期）用水概述："]
        lines.extend(_format_period(period) for period in self.periods)
        return "\n".join(lines)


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
