"""WeChat (ilink) QR-code login helpers.

Ported from the reference cn_im_hub wechat provider (openclaw-weixin protocol):
- POST /ilink/bot/get_bot_qrcode      -> obtain qrcode + content to encode
- GET  /ilink/bot/get_qrcode_status   -> long-poll scan status until confirmed

The confirmed response carries bot_token / ilink_bot_id, which are stored as
the channel credentials (wechat_token / wechat_account_id).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
from dataclasses import dataclass
from io import BytesIO
from typing import Any
from uuid import uuid4

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import WECHAT_DEFAULT_BASE_URL

_LOGGER = logging.getLogger(__name__)

_QR_LONG_POLL_TIMEOUT_MS = 35_000
_DEFAULT_API_TIMEOUT_MS = 15_000
_DEFAULT_ILINK_BOT_TYPE = "3"

try:
    import segno

    HAS_SEGNO = True
except ImportError:  # pragma: no cover - optional at runtime
    segno = None  # type: ignore[assignment]
    HAS_SEGNO = False


@dataclass(slots=True)
class WeixinLoginSession:
    qrcode: str
    qrcode_content: str  # text to encode into the QR image
    qrcode_data_url: str  # data:image/png;base64,... ("" when segno missing)


@dataclass(slots=True)
class WeixinLoginResult:
    connected: bool
    message: str
    token: str = ""
    account_id: str = ""
    base_url: str = ""
    already_connected: bool = False


def _random_wechat_uin() -> str:
    digest = hashlib.sha256(uuid4().bytes).digest()[:4]
    value = int.from_bytes(digest, "big", signed=False)
    return base64.b64encode(str(value).encode("utf-8")).decode("ascii")


def _build_headers(body: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "Content-Length": str(len(body.encode("utf-8"))),
        "X-WECHAT-UIN": _random_wechat_uin(),
        "iLink-App-Id": "bot",
        "iLink-App-ClientVersion": "1",
    }


def build_qr_data_url(text: str) -> str:
    """Render QR content as a PNG data URL (requires segno)."""
    if not HAS_SEGNO:
        return ""
    out = BytesIO()
    segno.make(text).save(out, kind="png", scale=6, border=2)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


async def async_start_weixin_login(
    hass: HomeAssistant,
    *,
    base_url: str = WECHAT_DEFAULT_BASE_URL,
    local_token_list: list[str] | None = None,
) -> WeixinLoginSession:
    """Request a login QR code from the ilink bot service."""
    session = async_get_clientsession(hass)
    url = (
        f"{base_url.rstrip('/')}"
        f"/ilink/bot/get_bot_qrcode?bot_type={_DEFAULT_ILINK_BOT_TYPE}"
    )
    payload = {
        "local_token_list": list(local_token_list or [])[:10],
        "base_info": {"channel_version": "epaper-im-hub"},
    }
    body = json.dumps(payload, ensure_ascii=False)
    timeout = aiohttp.ClientTimeout(total=_DEFAULT_API_TIMEOUT_MS / 1000)
    async with session.post(
        url, data=body.encode("utf-8"), headers=_build_headers(body), timeout=timeout
    ) as resp:
        raw = await resp.text()
        if resp.status >= 400:
            raise RuntimeError(f"get_bot_qrcode {resp.status}: {raw[:200]}")
    data = json.loads(raw) if raw else {}
    qrcode = str(data.get("qrcode") or "")
    content = str(data.get("qrcode_img_content") or "")
    if not qrcode or not content:
        raise ValueError("failed to fetch login QR code")
    return WeixinLoginSession(
        qrcode=qrcode,
        qrcode_content=content,
        qrcode_data_url=build_qr_data_url(content),
    )


async def async_wait_weixin_login(
    hass: HomeAssistant,
    *,
    login: WeixinLoginSession,
    base_url: str = WECHAT_DEFAULT_BASE_URL,
    timeout_ms: int = 30_000,
) -> WeixinLoginResult:
    """Long-poll the QR status until confirmed or timed out.

    Raises ValueError when the QR expired; TimeoutError when the user did
    not scan in time.
    """
    session = async_get_clientsession(hass)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(timeout_ms / 1000, 1)
    current_base = base_url
    while loop.time() < deadline:
        url = (
            f"{current_base.rstrip('/')}"
            f"/ilink/bot/get_qrcode_status?qrcode={login.qrcode}"
        )
        timeout = aiohttp.ClientTimeout(total=_QR_LONG_POLL_TIMEOUT_MS / 1000)
        try:
            async with session.get(
                url, headers={"iLink-App-ClientVersion": "1"}, timeout=timeout
            ) as resp:
                raw = await resp.text()
                if resp.status >= 400:
                    raise RuntimeError(f"get_qrcode_status {resp.status}: {raw[:200]}")
            data: dict[str, Any] = json.loads(raw) if raw else {}
        except TimeoutError:
            data = {"status": "wait"}
        except (RuntimeError, ValueError) as err:
            _LOGGER.warning("WeChat QR status poll failed: %s", err)
            data = {"status": "wait"}

        status = str(data.get("status") or "wait")
        if status == "confirmed":
            account_id = str(data.get("ilink_bot_id") or "")
            token = str(data.get("bot_token") or "")
            resolved_base = str(data.get("baseurl") or base_url)
            if not account_id or not token:
                raise ValueError("login confirmed but token/account id missing")
            return WeixinLoginResult(
                connected=True,
                message="与微信连接成功",
                token=token,
                account_id=account_id,
                base_url=resolved_base,
            )
        if status == "binded_redirect":
            return WeixinLoginResult(
                connected=False,
                already_connected=True,
                message="该机器人已绑定其他实例，无需重复扫码。",
            )
        if status == "scaned_but_redirect":
            redirect_host = str(data.get("redirect_host") or "").strip()
            if redirect_host:
                current_base = f"https://{redirect_host}"
                _LOGGER.info("WeChat login IDC redirect to %s", current_base)
            continue
        if status == "need_verifycode":
            _LOGGER.warning("WeChat login needs verification code on the phone")
            continue
        if status == "verify_code_blocked":
            _LOGGER.warning("WeChat login verification code blocked")
            continue
        if status == "expired":
            raise ValueError("wechat login QR expired")
        await asyncio.sleep(2)
    raise TimeoutError("wechat login timeout")
