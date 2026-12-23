"""Shared entity helpers for Suzhou HKCW."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .models import AccountInfo


def account_device_info(account: AccountInfo, entry: ConfigEntry) -> DeviceInfo:
    """Return the Home Assistant device description for one water account."""
    if account.address:
        name = f"{account.address}（{account.account_no}）"
    else:
        name = f"水务户号 {account.account_no}"

    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}:{account.key}")},
        manufacturer="苏州清源华衍水务",
        model="网上营业厅户号",
        name=name,
        serial_number=account.account_no,
        configuration_url="http://svr07.sz-hkcw.com/weixin/",
    )
