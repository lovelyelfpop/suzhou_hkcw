"""Data coordinator for the Suzhou HKCW integration."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import (
    ConfigEntryAuthFailed,
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util import dt as dt_util

from .api import HKCWApiClient, HKCWAuthError, HKCWError
from .const import (
    DOMAIN,
    HISTORY_ARCHIVE_LIMIT,
    HISTORY_MONTHS,
    SCAN_INTERVAL,
)
from .history_storage import BillingHistoryStorage
from .models import (
    AccountInfo,
    AccountSnapshot,
    AnnualUsage,
    UsagePeriod,
    build_usage_periods,
    merge_usage_periods,
)

_LOGGER = logging.getLogger(__name__)


class HKCWDataUpdateCoordinator(DataUpdateCoordinator[dict[str, AccountSnapshot]]):
    """Fetch all account data in one coordinated polling cycle."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: HKCWApiClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
            config_entry=entry,
        )
        self._client = client
        self._history_storage = BillingHistoryStorage(hass, entry.entry_id)
        self._history: dict[str, tuple[UsagePeriod, ...]] = {}
        self._history_loaded = False

    async def _async_update_data(self) -> dict[str, AccountSnapshot]:
        """Fetch account metadata, annual usage, bills, and meter readings."""
        if not self._history_loaded:
            self._history = await self._history_storage.async_load()
            self._history_loaded = True

        try:
            accounts = await self._client.async_get_accounts()
        except HKCWAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HKCWError as err:
            raise UpdateFailed(f"Unable to fetch water accounts: {err}") from err

        if not accounts:
            raise UpdateFailed("No water accounts are bound to this openid")

        begin_month, end_month = _history_window(dt_util.now().date())
        try:
            snapshots = await asyncio.gather(
                *(
                    self._async_fetch_account(account, begin_month, end_month)
                    for account in accounts
                )
            )
        except HKCWAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HKCWError as err:
            raise UpdateFailed(f"Unable to update water account data: {err}") from err

        data, updated_history, archive_changed = self._merge_history(snapshots)
        if archive_changed:
            try:
                await self._history_storage.async_save(updated_history)
            except (HomeAssistantError, OSError):
                _LOGGER.exception("Unable to persist billing history archive")
            else:
                self._history = updated_history

        if self.data is not None and set(self.data) != set(data):
            _LOGGER.info("The set of bound water accounts changed; reloading integration")
            self.hass.async_create_task(
                self.hass.config_entries.async_reload(self.config_entry.entry_id)
            )
        return data

    def _merge_history(
        self,
        snapshots: list[AccountSnapshot],
    ) -> tuple[
        dict[str, AccountSnapshot],
        dict[str, tuple[UsagePeriod, ...]],
        bool,
    ]:
        """Merge fetched periods into the archive and build entity snapshots."""
        updated_history = dict(self._history)
        archive_changed = False
        data: dict[str, AccountSnapshot] = {}

        for snapshot in snapshots:
            account_no = snapshot.account.account_no
            previous = self._history.get(account_no, ())
            merged = merge_usage_periods(
                previous,
                snapshot.periods,
                limit=HISTORY_ARCHIVE_LIMIT,
            )
            if merged != previous:
                updated_history[account_no] = merged
                archive_changed = True
            data[snapshot.account.key] = replace(
                snapshot,
                archived_periods=merged,
            )

        return data, updated_history, archive_changed

    async def _async_fetch_account(
        self,
        account: AccountInfo,
        begin_month: str,
        end_month: str,
    ) -> AccountSnapshot:
        annual_raw, meters, bills, due = await asyncio.gather(
            self._client.async_get_annual_usage(account.account_no),
            self._client.async_get_meters(account.account_id),
            self._client.async_get_bills(account.account_no, begin_month, end_month),
            self._client.async_get_due_summary(account.account_no),
        )

        if not meters:
            meters = list(dict.fromkeys(bill.meter_no for bill in bills if bill.meter_no))

        reading_lists = await asyncio.gather(
            *(
                self._client.async_get_meter_readings(
                    account.account_id,
                    meter_no,
                    begin_month,
                    end_month,
                )
                for meter_no in meters
            )
        )
        readings = [reading for group in reading_lists for reading in group]
        periods = build_usage_periods(bills, readings, limit=HISTORY_MONTHS)
        annual = _parse_annual_usage(annual_raw)
        return AccountSnapshot(
            account=account,
            annual=annual,
            periods=periods,
            due=due,
        )


def _history_window(today: date) -> tuple[str, str]:
    """Return a one-year, month-granularity query window accepted by the portal."""
    begin = date(today.year - 1, today.month, 1)
    end = date(today.year, today.month, 1)
    return begin.strftime("%Y-%m"), end.strftime("%Y-%m")


def _parse_annual_usage(raw: Mapping[str, Any]) -> AnnualUsage:
    first = _decimal(raw.get("firstStep")) or Decimal(0)
    second = _decimal(raw.get("secondStep")) or Decimal(0)
    third = _decimal(raw.get("thirdStep")) or Decimal(0)
    total = _decimal(raw.get("totalUsage")) or first + second + third
    current_usage = _decimal(raw.get("usage")) or Decimal(0)
    current_charges = _decimal(raw.get("charges")) or Decimal(0)
    return AnnualUsage(
        total=total,
        first=first,
        second=second,
        third=third,
        current_usage=current_usage,
        current_charges=current_charges,
    )


def _decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
