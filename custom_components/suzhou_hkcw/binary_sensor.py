"""Binary sensor platform for the Suzhou HKCW integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HKCWDataUpdateCoordinator
from .entity import account_device_info
from .models import AccountInfo, AccountSnapshot

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one arrears binary sensor for every bound account."""
    coordinator: HKCWDataUpdateCoordinator = entry.runtime_data
    async_add_entities(
        HKCWArrearsBinarySensor(coordinator, entry, snapshot.account)
        for snapshot in coordinator.data.values()
    )


class HKCWArrearsBinarySensor(
    CoordinatorEntity[HKCWDataUpdateCoordinator],
    BinarySensorEntity,
):
    """Indicate whether an account currently has an amount payable."""

    _attr_has_entity_name = True
    _attr_translation_key = "has_arrears"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(
        self,
        coordinator: HKCWDataUpdateCoordinator,
        entry: ConfigEntry,
        account: AccountInfo,
    ) -> None:
        super().__init__(coordinator)
        self._account_key = account.key
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{account.key}_has_arrears"
        self._attr_device_info = account_device_info(account, entry)

    @property
    def _snapshot(self) -> AccountSnapshot | None:
        return self.coordinator.data.get(self._account_key)

    @property
    def available(self) -> bool:
        """Return whether this account is still bound and present."""
        return super().available and self._snapshot is not None

    @property
    def is_on(self) -> bool | None:
        """Return true when at least one bill has a positive payable amount."""
        snapshot = self._snapshot
        if snapshot is None:
            return None
        return snapshot.due.has_arrears

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return a compact summary of the current arrears."""
        snapshot = self._snapshot
        if snapshot is None:
            return None
        return {
            "应缴金额": float(snapshot.due.total_payable),
            "待缴账单数": len(snapshot.due.bills),
            "滞纳金": float(snapshot.due.total_late_fee),
            "账期": [bill.month for bill in snapshot.due.bills],
        }
