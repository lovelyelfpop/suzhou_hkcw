"""Persistent billing history storage for Suzhou HKCW."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN, HISTORY_ARCHIVE_LIMIT
from .models import (
    UsagePeriod,
    deserialize_history,
    serialize_history,
)

STORAGE_VERSION = 1
_LOGGER = logging.getLogger(__name__)


class BillingHistoryStorage:
    """Store the retained billing periods outside the Recorder database."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store = Store[dict[str, Any]](
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{entry_id}",
            atomic_writes=True,
        )

    async def async_load(self) -> dict[str, tuple[UsagePeriod, ...]]:
        """Load and validate the local billing archive."""
        try:
            raw = await self._store.async_load()
        except (HomeAssistantError, OSError):
            _LOGGER.exception("Unable to load persisted billing history")
            return {}
        full_archive = deserialize_history(raw)
        archive = {
            account_no: periods[:HISTORY_ARCHIVE_LIMIT]
            for account_no, periods in full_archive.items()
        }
        if any(len(periods) > HISTORY_ARCHIVE_LIMIT for periods in full_archive.values()):
            try:
                await self._store.async_save(serialize_history(archive))
            except (HomeAssistantError, OSError):
                _LOGGER.exception("Unable to trim the persisted billing history archive")
        return archive

    async def async_save(
        self,
        archive: Mapping[str, tuple[UsagePeriod, ...]],
    ) -> None:
        """Atomically persist the retained billing archive."""
        retained = {
            account_no: tuple(
                sorted(
                    periods,
                    key=lambda period: period.month,
                    reverse=True,
                )[:HISTORY_ARCHIVE_LIMIT]
            )
            for account_no, periods in archive.items()
        }
        await self._store.async_save(serialize_history(retained))
