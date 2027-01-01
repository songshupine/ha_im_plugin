"""Config flow: create one hub, then add/remove IM channels via the options flow."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from . import const as C
from .providers.wechat_login import (
    HAS_SEGNO,
    async_start_weixin_login,
    async_wait_weixin_login,
)

_LOGGER = logging.getLogger(__name__)


def _channel_schema(platform: str) -> vol.Schema:
    """Return the credential schema for a platform."""
    if platform == C.PROVIDER_WECHAT:
        return vol.Schema({
            vol.Required(C.CONF_WECHAT_TOKEN): selector.TextSelector(),
            vol.Optional(C.CONF_WECHAT_BASE_URL, default=C.WECHAT_DEFAULT_BASE_URL): selector.TextSelector(),
            vol.Optional(C.CONF_WECHAT_ACCOUNT_ID, default=""): selector.TextSelector(),
        })
    if platform == C.PROVIDER_FEISHU:
        return vol.Schema({
            vol.Required(C.CONF_FEISHU_APP_ID): selector.TextSelector(),
            vol.Required(C.CONF_FEISHU_APP_SECRET): selector.TextSelector(),
        })
    if platform == C.PROVIDER_WECOM:
        return vol.Schema({
            vol.Required(C.CONF_WECOM_BOT_ID): selector.TextSelector(),
            vol.Required(C.CONF_WECOM_SECRET): selector.TextSelector(),
        })
    if platform == C.PROVIDER_QQ:
        return vol.Schema({
            vol.Required(C.CONF_QQ_APP_ID): selector.TextSelector(),
            vol.Required(C.CONF_QQ_CLIENT_SECRET): selector.TextSelector(),
        })
    if platform == C.PROVIDER_DINGTALK:
        return vol.Schema({
            vol.Required(C.CONF_DINGTALK_CLIENT_ID): selector.TextSelector(),
            vol.Required(C.CONF_DINGTALK_CLIENT_SECRET): selector.TextSelector(),
        })
    if platform == C.PROVIDER_XIAOYI:
        return vol.Schema({
            vol.Required(C.CONF_XIAOYI_AK): selector.TextSelector(),
            vol.Required(C.CONF_XIAOYI_SK): selector.TextSelector(),
            vol.Required(C.CONF_XIAOYI_AGENT_ID): selector.TextSelector(),
            vol.Optional(C.CONF_XIAOYI_WS_URL_1, default=C.XIAOYI_DEFAULT_WS_URL_1): selector.TextSelector(),
            vol.Optional(C.CONF_XIAOYI_WS_URL_2, default=C.XIAOYI_DEFAULT_WS_URL_2): selector.TextSelector(),
        })
    return vol.Schema({})


class EpaperImHubConfigFlow(ConfigFlow, domain=C.DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance")
        if user_input is not None:
            return self.async_create_entry(title="墨水屏消息桥", data={})
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({}),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EpaperImHubOptionsFlow(config_entry)


class EpaperImHubOptionsFlow(OptionsFlow):
    def __init__(self, config_entry: ConfigEntry) -> None:
        self._entry = config_entry
        self._channels: list[dict[str, Any]] = list(
            config_entry.options.get(C.CONF_CHANNELS, [])
        )
        self._platform: str = ""
        self._wechat_login = None
        self._qr_error: str = ""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        menu = {
            "add": "添加通信软件",
            "remove": "移除通信软件",
            "done": "完成",
        }
        schema = vol.Schema({
            vol.Required("action", default="done"): vol.In(menu)
        })
        if user_input is not None:
            action = user_input["action"]
            if action == "add":
                return await self.async_step_pick_platform()
            if action == "remove":
                return await self.async_step_remove()
            return self._finish()

        current = "\n".join(
            f"- {C.PROVIDER_NAMES.get(ch.get(C.CONF_PLATFORM), ch.get(C.CONF_PLATFORM))} "
            f"({ch.get(C.CONF_LABEL) or '默认'})"
            for ch in self._channels
        ) or "（暂无）"
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            description_placeholders={"current": current},
        )

    async def async_step_pick_platform(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            self._platform = user_input[C.CONF_PLATFORM]
            if self._platform == C.PROVIDER_WECHAT:
                return await self.async_step_wechat_qr()
            return await self.async_step_credentials()
        return self.async_show_form(
            step_id="pick_platform",
            data_schema=vol.Schema({
                vol.Required(C.CONF_PLATFORM): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=p, label=C.PROVIDER_NAMES[p])
                            for p in C.PROVIDERS
                        ]
                    )
                )
            }),
        )

    def _wechat_local_token_list(self) -> list[str]:
        """Return tokens of already-configured wechat channels (max 10).

        Lets the ilink server recognize an already-bound bot during scan and
        short-circuit with ``binded_redirect`` instead of issuing new ones.
        """
        tokens: list[str] = []
        for ch in self._channels:
            if ch.get(C.CONF_PLATFORM) != C.PROVIDER_WECHAT:
                continue
            token = str(ch.get(C.CONF_WECHAT_TOKEN, "")).strip()
            if token:
                tokens.append(token)
        return tokens[-10:]

    async def _async_prepare_wechat_qr(self) -> None:
        self._wechat_login = await async_start_weixin_login(
            self.hass,
            base_url=C.WECHAT_DEFAULT_BASE_URL,
            local_token_list=self._wechat_local_token_list(),
        )

    def _wechat_qr_placeholders(self) -> dict[str, str]:
        data_url = getattr(self._wechat_login, "qrcode_data_url", "")
        qr_md = f"![Weixin QR]({data_url})" if data_url else ""
        return {"qr_markdown": qr_md}

    async def async_step_wechat_qr(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """QR-code binding for the personal-WeChat channel.

        First call shows the QR image; pressing 提交 triggers a wait for the
        scan result. On success the channel is created automatically — no
        manual token entry needed. Falls back to the manual form when QR
        generation is unavailable (segno missing / network error).
        """
        if user_input is None:
            try:
                await self._async_prepare_wechat_qr()
            except Exception as err:
                _LOGGER.warning("WeChat QR fetch failed: %s", err)
                self._qr_error = "qr_start_failed" if HAS_SEGNO else "qr_no_segno"
                return await self.async_step_credentials_manual()
            return self.async_show_form(
                step_id="wechat_qr",
                data_schema=vol.Schema({}),
                description_placeholders=self._wechat_qr_placeholders(),
            )

        # User pressed submit -> wait for scan confirmation.
        try:
            result = await async_wait_weixin_login(
                self.hass,
                login=self._wechat_login,
                base_url=C.WECHAT_DEFAULT_BASE_URL,
                timeout_ms=30_000,
            )
        except Exception as err:
            _LOGGER.warning("WeChat QR wait failed: %s", err)
            # Expired / not scanned in time: refresh to a new QR and re-show.
            try:
                await self._async_prepare_wechat_qr()
            except Exception as refresh_err:
                _LOGGER.warning("WeChat QR refresh failed: %s", refresh_err)
            return self.async_show_form(
                step_id="wechat_qr",
                data_schema=vol.Schema({}),
                errors={"base": "qr_not_confirmed"},
                description_placeholders=self._wechat_qr_placeholders(),
            )

        if result.already_connected:
            return self.async_abort(reason="wechat_already_connected")

        channel: dict[str, Any] = {
            C.CONF_PLATFORM: C.PROVIDER_WECHAT,
            C.CONF_ENABLED: True,
            C.CONF_LABEL: C.PROVIDER_NAMES.get(C.PROVIDER_WECHAT, "wechat"),
            C.CONF_WECHAT_TOKEN: result.token,
            C.CONF_WECHAT_ACCOUNT_ID: result.account_id,
            C.CONF_WECHAT_BASE_URL: result.base_url or C.WECHAT_DEFAULT_BASE_URL,
        }
        self._channels.append(channel)
        return await self.async_step_init()

    async def async_step_credentials_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manual token entry, used as the QR fallback path."""
        if user_input is not None:
            channel = dict(user_input)
            channel[C.CONF_PLATFORM] = C.PROVIDER_WECHAT
            channel[C.CONF_ENABLED] = True
            channel[C.CONF_LABEL] = C.PROVIDER_NAMES.get(
                C.PROVIDER_WECHAT, "wechat"
            )
            self._channels.append(channel)
            return await self.async_step_init()
        qr_error = getattr(self, "_qr_error", "")
        return self.async_show_form(
            step_id="credentials_manual",
            data_schema=_channel_schema(C.PROVIDER_WECHAT),
            errors={"base": qr_error} if qr_error else None,
        )

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            channel = dict(user_input)
            channel[C.CONF_PLATFORM] = self._platform
            channel[C.CONF_ENABLED] = True
            channel[C.CONF_LABEL] = C.PROVIDER_NAMES.get(self._platform, self._platform)
            self._channels.append(channel)
            return await self.async_step_init()
        errors: dict[str, str] = {}
        schema = _channel_schema(self._platform)
        if not schema.schema:
            errors["base"] = "unsupported_platform"
        return self.async_show_form(
            step_id="credentials", data_schema=schema, errors=errors
        )

    async def async_step_remove(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if not self._channels:
            return await self.async_step_init()
        options = {
            str(i): f"{C.PROVIDER_NAMES.get(ch.get(C.CONF_PLATFORM), '')} "
                    f"({ch.get(C.CONF_LABEL) or i})"
            for i, ch in enumerate(self._channels)
        }
        if user_input is not None:
            idx = int(user_input["channel"])
            if 0 <= idx < len(self._channels):
                self._channels.pop(idx)
            return await self.async_step_init()
        return self.async_show_form(
            step_id="remove",
            data_schema=vol.Schema({
                vol.Required("channel"): vol.In(options)
            }),
        )

    def _finish(self) -> FlowResult:
        return self.async_create_entry(title="", data={C.CONF_CHANNELS: self._channels})
