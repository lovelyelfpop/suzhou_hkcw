"""Config flow for the Suzhou HKCW integration."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import (
    HKCWApiClient,
    HKCWAuthError,
    HKCWConnectionError,
    HKCWError,
)
from .const import CONF_OPENID, DOMAIN
from .models import AccountInfo

_OPENID_PATTERN = re.compile(r"[?&#]openid=([^&#]+)", re.IGNORECASE)


def normalize_openid(value: str) -> str:
    """Accept a raw openid or a web portal URL containing one."""
    value = value.strip()
    if match := _OPENID_PATTERN.search(value):
        return unquote(match.group(1)).strip()
    return value


def openid_unique_id(openid: str) -> str:
    """Create a non-sensitive stable unique id for an openid."""
    return hashlib.sha256(openid.encode()).hexdigest()


class HKCWConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Suzhou HKCW."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle the initial configuration."""
        errors: dict[str, str] = {}
        if user_input is not None:
            openid = normalize_openid(str(user_input[CONF_OPENID]))
            accounts, error = await self._async_validate_openid(openid)
            if error:
                errors["base"] = error
            elif accounts is not None:
                await self.async_set_unique_id(openid_unique_id(openid))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=self._entry_title(accounts),
                    data={CONF_OPENID: openid},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_OPENID): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.TEXT)
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Start reauthentication."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Ask for a new openid."""
        errors: dict[str, str] = {}
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        if entry is None:
            return self.async_abort(reason="reauth_entry_not_found")

        if user_input is not None:
            openid = normalize_openid(str(user_input[CONF_OPENID]))
            accounts, error = await self._async_validate_openid(openid)
            if error:
                errors["base"] = error
            elif accounts is not None:
                self.hass.config_entries.async_update_entry(
                    entry,
                    title=self._entry_title(accounts),
                    data={**entry.data, CONF_OPENID: openid},
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_OPENID): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.TEXT)
                    )
                }
            ),
            description_placeholders={
                "account": entry.title,
            },
            errors=errors,
        )

    async def _async_validate_openid(
        self, openid: str
    ) -> tuple[list[AccountInfo] | None, str | None]:
        if not openid:
            return None, "invalid_openid"

        client = HKCWApiClient(async_get_clientsession(self.hass), openid)
        try:
            accounts = await client.async_get_accounts()
        except HKCWAuthError:
            return None, "invalid_auth"
        except HKCWConnectionError:
            return None, "cannot_connect"
        except HKCWError:
            return None, "unknown"
        if not accounts:
            return None, "no_accounts"
        return accounts, None

    @staticmethod
    def _entry_title(accounts: list[AccountInfo]) -> str:
        if len(accounts) == 1 and accounts[0].address:
            return accounts[0].address
        return f"清源华衍水务（{len(accounts)} 个户号）"
