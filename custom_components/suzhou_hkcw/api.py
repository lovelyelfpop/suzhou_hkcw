"""Client for the Suzhou HKCW online service."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import BASE_URL, REQUEST_TIMEOUT
from .models import (
    AccountDue,
    AccountInfo,
    Bill,
    MeterReading,
    build_due_summary,
)


class HKCWError(Exception):
    """Base exception for HKCW API errors."""


class HKCWAuthError(HKCWError):
    """Raised when the configured openid is not accepted."""


class HKCWConnectionError(HKCWError):
    """Raised when the service cannot be reached."""


class HKCWApiError(HKCWError):
    """Raised when the service returns an application error."""

    def __init__(self, message: str, code: int | str | None = None) -> None:
        super().__init__(message)
        self.code = code


class HKCWApiClient:
    """Small async client for the endpoints used by the web portal."""

    def __init__(
        self,
        session: ClientSession,
        openid: str,
        *,
        base_url: str = BASE_URL,
    ) -> None:
        self._session = session
        self._openid = openid
        self._base_url = base_url.rstrip("/")
        self._semaphore = asyncio.Semaphore(4)

    async def _async_request(
        self,
        path: str,
        *,
        params: Mapping[str, str | int | float] | None = None,
    ) -> Mapping[str, Any]:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Referer": f"{self._base_url}/weixin/",
            "token": self._openid,
            "User-Agent": "HomeAssistant-SuzhouHKCW/0.1",
        }
        try:
            async with (
                self._semaphore,
                self._session.get(
                    f"{self._base_url}{path}",
                    params=params,
                    headers=headers,
                    timeout=ClientTimeout(total=REQUEST_TIMEOUT),
                ) as response,
            ):
                if response.status in (401, 403):
                    raise HKCWAuthError("The configured openid is not valid")
                response.raise_for_status()
                payload = await response.json(content_type=None)
        except HKCWAuthError:
            raise
        except (TimeoutError, ClientError) as err:
            raise HKCWConnectionError(str(err)) from err
        except ValueError as err:
            raise HKCWApiError("The service returned invalid JSON") from err

        if not isinstance(payload, Mapping):
            raise HKCWApiError("The service returned an unexpected response")
        if payload.get("success") is False or payload.get("code") in (401, 403):
            if payload.get("code") in (401, 403):
                raise HKCWAuthError(str(payload.get("msg", "Unauthorized")))
            raise HKCWApiError(
                str(payload.get("msg") or payload.get("message") or "API request failed"),
                payload.get("code"),
            )
        return payload

    async def async_get_accounts(self) -> list[AccountInfo]:
        """Return all household accounts bound to the openid."""
        payload = await self._async_request(
            "/api/wechat/account/bind", params={"openid": self._openid}
        )
        raw_accounts = payload.get("obj") or []
        if not isinstance(raw_accounts, list):
            raise HKCWApiError("The account response is not a list")

        accounts: list[AccountInfo] = []
        for raw in raw_accounts:
            if not isinstance(raw, Mapping):
                continue
            account_no = str(raw.get("accountNo") or "").strip()
            if not account_no:
                continue
            accounts.append(
                AccountInfo(
                    account_id=str(raw.get("id") or "").strip(),
                    account_no=account_no,
                    address=str(raw.get("newAddress") or "").strip(),
                    is_default=bool(raw.get("defaultAccount")),
                )
            )
        return accounts

    async def async_get_annual_usage(self, account_no: str) -> Mapping[str, Any]:
        """Return annual and tier usage for an account."""
        payload = await self._async_request(
            "/api/wechat/account/bill", params={"accountNo": account_no}
        )
        obj = payload.get("obj")
        if not isinstance(obj, Mapping):
            raise HKCWApiError("The annual usage response is invalid")
        return obj

    async def async_get_meters(self, account_id: str) -> list[str]:
        """Return meter numbers attached to an account."""
        payload = await self._async_request(
            "/api/wechat/meter/list", params={"accountId": account_id}
        )
        raw_meters = payload.get("obj") or []
        if not isinstance(raw_meters, list):
            raise HKCWApiError("The meter response is not a list")
        return _unique_strings(
            str(item.get("no") or "").strip() for item in raw_meters if isinstance(item, Mapping)
        )

    async def async_get_due_summary(self, account_no: str) -> AccountDue:
        """Return unpaid bills; business code 22 means no arrears."""
        try:
            payload = await self._async_request(
                "/api/wechat/revenue/loadWaterFee",
                params={"accountNo": account_no},
            )
        except HKCWApiError as err:
            if str(err.code) == "22":
                return AccountDue()
            raise

        obj = payload.get("obj")
        if obj is None:
            return AccountDue()
        if not isinstance(obj, Mapping):
            raise HKCWApiError("The unpaid bill response is invalid")
        records = obj.get("payRecordInfoDtoList") or []
        if not isinstance(records, list):
            raise HKCWApiError("The unpaid bill list is invalid")
        return build_due_summary(records)

    async def async_get_bills(
        self, account_no: str, begin_month: str, end_month: str
    ) -> list[Bill]:
        """Return historical bills, newest first."""
        payload = await self._async_request(
            "/api/wechat/revenue/loadHistoryBill",
            params={
                "accountNo": account_no,
                "beginDateTime": begin_month,
                "endDateTime": end_month,
            },
        )
        raw_bills = payload.get("obj") or []
        if not isinstance(raw_bills, list):
            raise HKCWApiError("The bill response is not a list")
        return [
            Bill(
                month=str(item.get("month") or "").strip(),
                amount=item.get("amount"),
                meter_no=str(item.get("meterNo") or "").strip(),
                fee_id=str(item.get("feeId") or "").strip(),
            )
            for item in raw_bills
            if isinstance(item, Mapping) and str(item.get("month") or "").strip()
        ]

    async def async_get_meter_readings(
        self,
        account_id: str,
        meter_no: str,
        begin_month: str,
        end_month: str,
    ) -> list[MeterReading]:
        """Return billing-period water volume readings for one meter."""
        payload = await self._async_request(
            "/api/wechat/WaterVolume/queryWaterVolumeByTime",
            params={
                "accountId": account_id,
                "meterNo": meter_no,
                "beginTime": begin_month,
                "endTime": end_month,
            },
        )
        raw_readings = payload.get("obj") or []
        if not isinstance(raw_readings, list):
            raise HKCWApiError("The water volume response is not a list")
        readings: list[MeterReading] = []
        for item in raw_readings:
            if not isinstance(item, Mapping):
                continue
            month = str(item.get("copyMeterTime") or "").strip()
            if month:
                readings.append(
                    MeterReading(
                        month=month,
                        usage=item.get("currentVolume"),
                        meter_no=meter_no,
                    )
                )
        return readings


def _unique_strings(values: Iterable[str]) -> list[str]:
    """Return non-empty strings while preserving order."""
    return list(dict.fromkeys(value for value in values if value))
