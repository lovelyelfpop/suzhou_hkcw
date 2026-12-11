"""Sensor platform for the Suzhou HKCW integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HKCWDataUpdateCoordinator
from .models import AccountInfo, AccountSnapshot

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class HKCWSensorEntityDescription(SensorEntityDescription):
    """Describe a Suzhou HKCW sensor."""


SENSORS: tuple[HKCWSensorEntityDescription, ...] = (
    HKCWSensorEntityDescription(
        key="current_stage",
        translation_key="current_stage",
        icon="mdi:stairs",
        device_class=SensorDeviceClass.ENUM,
        options=["第1阶梯", "第2阶梯", "第3阶梯"],
    ),
    HKCWSensorEntityDescription(
        key="annual_total",
        translation_key="annual_total",
        icon="mdi:water-circle",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    HKCWSensorEntityDescription(
        key="annual_first",
        translation_key="annual_first",
        icon="mdi:water",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    HKCWSensorEntityDescription(
        key="annual_second",
        translation_key="annual_second",
        icon="mdi:water",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    HKCWSensorEntityDescription(
        key="annual_third",
        translation_key="annual_third",
        icon="mdi:water",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    HKCWSensorEntityDescription(
        key="history",
        translation_key="history",
        icon="mdi:history",
    ),
    HKCWSensorEntityDescription(
        key="last_period_usage",
        translation_key="last_period_usage",
        icon="mdi:water-outline",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    HKCWSensorEntityDescription(
        key="last_period_bill",
        translation_key="last_period_bill",
        icon="mdi:cash",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="CNY",
        suggested_display_precision=2,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up all sensor entities for every bound account."""
    coordinator: HKCWDataUpdateCoordinator = entry.runtime_data
    async_add_entities(
        HKCWAccountSensor(coordinator, entry, snapshot.account, description)
        for snapshot in coordinator.data.values()
        for description in SENSORS
    )


class HKCWAccountSensor(CoordinatorEntity[HKCWDataUpdateCoordinator], SensorEntity):
    """Representation of one Suzhou HKCW sensor."""

    entity_description: HKCWSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: HKCWDataUpdateCoordinator,
        entry: ConfigEntry,
        account: AccountInfo,
        description: HKCWSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._account_key = account.key
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{account.key}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}:{account.key}")},
            manufacturer="苏州清源华衍水务",
            model="网上营业厅户号",
            name=_device_name(account),
            serial_number=account.account_no,
            configuration_url="http://svr07.sz-hkcw.com/weixin/",
        )

    @property
    def _snapshot(self) -> AccountSnapshot | None:
        return self.coordinator.data.get(self._account_key)

    @property
    def available(self) -> bool:
        """Return whether this account is still bound and present."""
        return super().available and self._snapshot is not None

    @property
    def native_value(self) -> str | float | None:
        """Return the sensor state."""
        snapshot = self._snapshot
        if snapshot is None:
            return None

        key = self.entity_description.key
        if key == "current_stage":
            return f"第{snapshot.annual.stage}阶梯"
        if key == "annual_total":
            return float(snapshot.annual.total)
        if key == "annual_first":
            return float(snapshot.annual.first)
        if key == "annual_second":
            return float(snapshot.annual.second)
        if key == "annual_third":
            return float(snapshot.annual.third)
        if key == "history":
            return snapshot.history_text

        last_period = snapshot.last_period
        if last_period is None:
            return None
        if key == "last_period_usage":
            return float(last_period.usage)
        if key == "last_period_bill":
            return float(last_period.amount)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose machine-readable details needed for dashboards and automations."""
        snapshot = self._snapshot
        if snapshot is None:
            return None

        key = self.entity_description.key
        if key == "current_stage":
            return {
                "阶梯序号": snapshot.annual.stage,
                "年度累计用水量": float(snapshot.annual.total),
            }
        if key == "history":
            return {
                "账期数": len(snapshot.periods),
                "各期明细": [
                    {
                        "month": period.month,
                        "usage": float(period.usage),
                        "amount": float(period.amount),
                        "unit_price": (
                            float(period.unit_price) if period.unit_price is not None else None
                        ),
                    }
                    for period in snapshot.periods
                ],
            }
        if key in ("last_period_usage", "last_period_bill"):
            last_period = snapshot.last_period
            if last_period is None:
                return None
            return {
                "账期": last_period.month,
                "水量": float(last_period.usage),
                "金额": float(last_period.amount),
                "平均单价": (
                    float(last_period.unit_price) if last_period.unit_price is not None else None
                ),
            }
        return None


def _device_name(account: AccountInfo) -> str:
    if account.address:
        return f"{account.address}（{account.account_no}）"
    return f"水务户号 {account.account_no}"
