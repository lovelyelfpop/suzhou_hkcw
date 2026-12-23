"""Tests for pure Suzhou HKCW data processing."""

from __future__ import annotations

import importlib.util
import sys
from decimal import Decimal
from pathlib import Path

MODELS_PATH = Path(__file__).parents[1] / "custom_components" / "suzhou_hkcw" / "models.py"
SPEC = importlib.util.spec_from_file_location("suzhou_hkcw_models", MODELS_PATH)
assert SPEC is not None and SPEC.loader is not None
MODELS = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODELS
SPEC.loader.exec_module(MODELS)

AccountInfo = MODELS.AccountInfo
AccountSnapshot = MODELS.AccountSnapshot
AnnualUsage = MODELS.AnnualUsage
Bill = MODELS.Bill
MeterReading = MODELS.MeterReading
build_usage_periods = MODELS.build_usage_periods
build_due_summary = MODELS.build_due_summary
deserialize_history = MODELS.deserialize_history
merge_usage_periods = MODELS.merge_usage_periods
serialize_history = MODELS.serialize_history


def test_annual_stage() -> None:
    assert AnnualUsage(Decimal(0), Decimal(0), Decimal(0), Decimal(0)).stage == 1
    assert AnnualUsage(Decimal(100), Decimal(100), Decimal(0), Decimal(0)).stage == 1
    assert AnnualUsage(Decimal(200), Decimal(180), Decimal(20), Decimal(0)).stage == 2
    assert AnnualUsage(Decimal(400), Decimal(180), Decimal(180), Decimal(40)).stage == 3


def test_history_is_paired_and_formatted() -> None:
    bills = [
        Bill("202610", "81.8400", "M1", "1"),
        Bill("202608", "88.6600", "M1", "2"),
        Bill("202606", "75.0200", "M1", "3"),
        Bill("202604", "71.6100", "M1", "4"),
        Bill("202602", "71.6100", "M1", "5"),
        Bill("202512", "51.1500", "M1", "6"),
    ]
    readings = [
        MeterReading("202610", "24", "M1"),
        MeterReading("202608", "26", "M1"),
        MeterReading("202606", "22", "M1"),
        MeterReading("202604", "21", "M1"),
        MeterReading("202602", "21", "M1"),
        MeterReading("202512", "15", "M1"),
    ]
    period_tuple = build_usage_periods(bills, readings)
    assert [period.month for period in period_tuple] == [
        "202610",
        "202608",
        "202606",
        "202604",
        "202602",
        "202512",
    ]
    assert period_tuple[0].unit_price == Decimal("3.41")

    snapshot = AccountSnapshot(
        AccountInfo("id", "01520150304", "测试地址"),
        AnnualUsage(Decimal(114), Decimal(114), Decimal(0), Decimal(0)),
        period_tuple,
    )
    assert snapshot.history_text == (
        "最近一年（6期）用水概述：\n"
        "202610：3.41 × 24m³ = ￥81.84\n"
        "202608：3.41 × 26m³ = ￥88.66\n"
        "202606：3.41 × 22m³ = ￥75.02\n"
        "202604：3.41 × 21m³ = ￥71.61\n"
        "202602：3.41 × 21m³ = ￥71.61\n"
        "202512：3.41 × 15m³ = ￥51.15"
    )
    assert snapshot.recent_year_total_usage == Decimal(129)
    assert snapshot.recent_year_total_cost == Decimal("439.8900")
    assert snapshot.total_cost_for_year(2026) == Decimal("388.7400")
    assert snapshot.total_cost_for_year(2025) == Decimal("51.1500")


def test_multiple_meters_are_aggregated() -> None:
    bills = [
        Bill("202610", "10", "M1", "1"),
        Bill("202610", "20", "M2", "2"),
    ]
    readings = [
        MeterReading("202610", "2", "M1"),
        MeterReading("202610", "5", "M2"),
    ]
    period = build_usage_periods(bills, readings)[0]
    assert period.usage == Decimal(7)
    assert period.amount == Decimal(30)
    assert period.unit_price == Decimal("4.29")


def test_due_summary_totals_payable_and_deduplicates_bills() -> None:
    due = build_due_summary(
        [
            {
                "feeId": "fee-1",
                "mon": "202610",
                "meterNo": "M1",
                "ysl": "24.00",
                "cbje": "81.84",
                "scye": "10.00",
                "bcye": "5.00",
                "znj": "0.00",
                "payJe": "81.84",
            },
            {
                "feeId": "fee-2",
                "mon": "202608",
                "meterNo": "M1",
                "ysl": "26.00",
                "cbje": "88.66",
                "scye": "6.00",
                "bcye": "2.00",
                "znj": "1.34",
                "payJe": "90.00",
            },
            {"feeId": "fee-1", "mon": "202610", "payJe": "81.84"},
        ]
    )

    assert len(due.bills) == 2
    assert due.total_payable == Decimal("171.84")
    assert due.total_late_fee == Decimal("1.34")
    assert due.has_arrears is True
    assert due.bills[0].usage == Decimal("24.00")
    assert due.bills[0].current_balance == Decimal("5.00")


def test_due_summary_without_bills_is_zero() -> None:
    due = build_due_summary([])

    assert due.bills == ()
    assert due.total_payable == Decimal(0)
    assert due.total_late_fee == Decimal(0)
    assert due.has_arrears is False


def test_history_archive_keeps_old_periods_and_updates_same_month() -> None:
    archived = (
        MODELS.UsagePeriod("202608", Decimal(26), Decimal("88.66")),
        MODELS.UsagePeriod("202512", Decimal(15), Decimal("51.15")),
        MODELS.UsagePeriod("202506", Decimal(38), Decimal("129.58")),
    )
    current = (
        MODELS.UsagePeriod("202610", Decimal(24), Decimal("81.84")),
        MODELS.UsagePeriod("202608", Decimal(25), Decimal("85.25")),
    )

    merged = merge_usage_periods(archived, current)

    assert [period.month for period in merged] == [
        "202610",
        "202608",
        "202512",
        "202506",
    ]
    assert merged[1].usage == Decimal(25)
    assert merged[1].amount == Decimal("85.25")


def test_history_archive_keeps_only_36_newest_records() -> None:
    all_periods = [
        MODELS.UsagePeriod(
            f"{2020 + index // 12:04d}{index % 12 + 1:02d}",
            Decimal(index + 1),
            Decimal(index + 1),
        )
        for index in range(40)
    ]

    merged = merge_usage_periods(all_periods, (), limit=36)

    assert len(merged) == 36
    assert [period.month for period in merged] == sorted(
        (period.month for period in all_periods),
        reverse=True,
    )[:36]
    assert merged[-1].month == "202005"


def test_history_archive_serialization_round_trip() -> None:
    archive = {
        "01520150304": (
            MODELS.UsagePeriod("202610", Decimal(24), Decimal("81.8400")),
            MODELS.UsagePeriod("202608", Decimal(26), Decimal("88.6600")),
        )
    }

    encoded = serialize_history(archive)
    restored = deserialize_history(encoded)

    assert restored == archive
    assert encoded["accounts"]["01520150304"]["202610"] == {
        "usage": "24",
        "amount": "81.8400",
    }
    assert len(deserialize_history(encoded, limit=1)["01520150304"]) == 1


def test_history_archive_ignores_invalid_stored_periods() -> None:
    restored = deserialize_history(
        {
            "accounts": {
                "account": {
                    "202610": {"usage": "24", "amount": "81.84"},
                    "bad-month": {"usage": "1", "amount": "2"},
                    "202608": {"usage": "NaN", "amount": "88.66"},
                }
            }
        }
    )

    assert [period.month for period in restored["account"]] == ["202610"]
