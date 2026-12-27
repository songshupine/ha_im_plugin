"""IM providers for epaper_im_hub.

Each provider implements a single async coroutine that connects to its platform,
extracts inbound text, and forwards it to the shared inbox via a callback.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from homeassistant.core import HomeAssistant

# Callback signature: async (text, sender, channel) -> None
InboundCallback = Callable[[str, str, str], Awaitable[None]]


async def async_start_provider(
    hass: HomeAssistant,
    platform: str,
    config: dict,
    on_message: InboundCallback,
) -> object:
    """Start a provider, returning a handle with .status() and .stop()."""
    if platform == "wechat":
        from .wechat import WeChatClient

        client = WeChatClient(hass, config, on_message)
    elif platform == "feishu":
        from .feishu import FeishuClient

        client = FeishuClient(hass, config, on_message)
    elif platform == "wecom":
        from .wecom import WeComClient

        client = WeComClient(hass, config, on_message)
    elif platform == "qq":
        from .qq import QQClient

        client = QQClient(hass, config, on_message)
    elif platform == "dingtalk":
        from .dingtalk import DingTalkClient

        client = DingTalkClient(hass, config, on_message)
    elif platform == "xiaoyi":
        from .xiaoyi import XiaoYiClient

        client = XiaoYiClient(hass, config, on_message)
    else:
        raise ValueError(f"Unknown platform: {platform}")

    await client.async_start()
    return client
