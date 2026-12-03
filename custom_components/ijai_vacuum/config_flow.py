"""Config flow: Xiaomi account login by QR code, then pick the robot from the account.

The Xiaomi password never reaches Home Assistant: the user approves the login in the Mi Home
app (scan the QR code) or on the Xiaomi website, and only the cloud session is stored.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback

from .const import (
    CONF_DID,
    CONF_HOST,
    CONF_MAC,
    CONF_MODEL,
    CONF_OWNER_UID,
    CONF_REGION,
    CONF_SESSION,
    CONF_TOKEN,
    DOMAIN,
    SUPPORTED_MODELS,
)
from .lib.cloud.xiaomi_cloud import CloudAuthError, CloudDevice, CloudError, QrLogin, XiaomiCloud

_LOGGER = logging.getLogger(__name__)


class IjaiConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._cloud: XiaomiCloud | None = None
        self._qr: QrLogin | None = None
        self._task: asyncio.Task | None = None
        self._failure: str = "unknown"
        self._devices: dict[str, CloudDevice] = {}

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return IjaiOptionsFlow()

    # ---- login ---------------------------------------------------------------
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="user")
        return await self._start_qr()

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self._start_qr()

    async def _start_qr(self) -> ConfigFlowResult:
        from . import make_cloud  # noqa: PLC0415 - avoid importing the integration at flow import time

        await self._close_cloud()
        self._cloud = make_cloud(self.hass, None)
        try:
            self._qr = await self._cloud.start_qr_login()
        except (CloudError, OSError) as exc:
            _LOGGER.warning("Xiaomi QR login could not start: %s", exc)
            await self._close_cloud()
            return self.async_abort(reason="cannot_connect")
        self._task = None
        return await self.async_step_qr()

    async def async_step_qr(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._cloud and self._qr
        if self._task is None:
            self._task = self.hass.async_create_task(self._cloud.wait_qr_login(self._qr), f"{DOMAIN} QR login")
        if not self._task.done():
            return self.async_show_progress(
                step_id="qr", progress_action="wait_qr", progress_task=self._task,
                description_placeholders={"qr_url": self._qr.qr_image_url, "login_url": self._qr.login_url},
            )
        try:
            self._task.result()
        except CloudAuthError as exc:
            _LOGGER.info("QR login not completed: %s", exc)
            self._failure = "qr_timeout"
            return self.async_show_progress_done(next_step_id="login_failed")
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("QR login failed: %s", exc)
            self._failure = "cannot_connect"
            return self.async_show_progress_done(next_step_id="login_failed")
        return self.async_show_progress_done(next_step_id="device")

    async def async_step_login_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self._close_cloud()
        return self.async_abort(reason=self._failure)

    # ---- robot selection -----------------------------------------------------
    async def async_step_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._cloud and self._cloud.session
        if not self._devices:
            try:
                devices = await self._cloud.list_devices_all_regions()
            except (CloudError, OSError) as exc:
                _LOGGER.warning("device list failed: %s", exc)
                await self._close_cloud()
                return self.async_abort(reason="cannot_connect")
            self._devices = {d.did: d for d in devices if d.model in SUPPORTED_MODELS}
            if not self._devices:
                models = sorted({d.model for d in devices if d.model.startswith(("ijai.", "xiaomi.vacuum", "roborock."))})
                await self._close_cloud()
                return self.async_abort(reason="no_devices",
                                        description_placeholders={"found": ", ".join(models) or "—"})

        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            dev = self._devices.get(entry.data[CONF_DID])
            if dev is None:
                await self._close_cloud()
                return self.async_abort(reason="wrong_account")
            return await self._finish(dev)

        if user_input is not None:
            return await self._finish(self._devices[user_input[CONF_DID]])

        configured = self._async_current_ids(include_ignore=False)
        choices = {
            did: f"{d.name} — {SUPPORTED_MODELS[d.model]} ({d.local_ip or 'IP ?'})"
            for did, d in self._devices.items() if did not in configured
        }
        if not choices:
            await self._close_cloud()
            return self.async_abort(reason="already_configured")
        return self.async_show_form(step_id="device", data_schema=vol.Schema({vol.Required(CONF_DID): vol.In(choices)}))

    async def _finish(self, dev: CloudDevice) -> ConfigFlowResult:
        assert self._cloud and self._cloud.session
        session = self._cloud.session
        session.region = dev.region
        data = {
            CONF_SESSION: session.to_dict(),
            CONF_DID: dev.did,
            CONF_MODEL: dev.model,
            CONF_MAC: dev.mac,
            CONF_OWNER_UID: dev.owner_uid,
            CONF_TOKEN: dev.token,
            CONF_HOST: dev.local_ip,
            CONF_REGION: dev.region,
        }
        await self._close_cloud()
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=data)
        await self.async_set_unique_id(dev.did)
        self._abort_if_unique_id_configured(updates=data)
        return self.async_create_entry(title=dev.name or SUPPORTED_MODELS[dev.model], data=data)

    async def _close_cloud(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        if self._cloud:
            await self._cloud.close()
            self._cloud = None

    @callback
    def async_remove(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        if self._cloud:
            self.hass.async_create_task(self._cloud.close())
            self._cloud = None


class IjaiOptionsFlow(OptionsFlow):
    """Local IP override (the cloud may report a stale address)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={CONF_HOST: user_input.get(CONF_HOST, "").strip()})
        current = self.config_entry.options.get(CONF_HOST) or self.config_entry.data.get(CONF_HOST) or ""
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Optional(CONF_HOST, default=current): str}),
        )
