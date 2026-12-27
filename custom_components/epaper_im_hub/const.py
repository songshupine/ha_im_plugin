"""Constants for the 墨水屏消息桥 (e-paper IM inbox) integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "epaper_im_hub"

# Platforms (aligned with ha-china/cn_im_hub provider keys)
PROVIDER_FEISHU: Final = "feishu"
PROVIDER_WECOM: Final = "wecom"
PROVIDER_QQ: Final = "qq"
PROVIDER_DINGTALK: Final = "dingtalk"
PROVIDER_WECHAT: Final = "wechat"
PROVIDER_XIAOYI: Final = "xiaoyi"

PROVIDERS: Final = (
    PROVIDER_WECHAT,
    PROVIDER_FEISHU,
    PROVIDER_WECOM,
    PROVIDER_QQ,
    PROVIDER_DINGTALK,
    PROVIDER_XIAOYI,
)

PROVIDER_NAMES: Final = {
    PROVIDER_WECHAT: "个人微信 (ilink)",
    PROVIDER_FEISHU: "飞书",
    PROVIDER_WECOM: "企业微信",
    PROVIDER_QQ: "QQ 机器人",
    PROVIDER_DINGTALK: "钉钉",
    PROVIDER_XIAOYI: "小艺",
}

# Options keys
CONF_CHANNELS: Final = "channels"
CONF_PLATFORM: Final = "platform"
CONF_ENABLED: Final = "enabled"
CONF_LABEL: Final = "label"

# Provider credential keys
CONF_WECHAT_TOKEN: Final = "wechat_token"
CONF_WECHAT_BASE_URL: Final = "wechat_base_url"
CONF_WECHAT_ACCOUNT_ID: Final = "wechat_account_id"
WECHAT_DEFAULT_BASE_URL: Final = "https://ilinkai.weixin.qq.com"

CONF_FEISHU_APP_ID: Final = "app_id"
CONF_FEISHU_APP_SECRET: Final = "app_secret"

CONF_WECOM_BOT_ID: Final = "bot_id"
CONF_WECOM_SECRET: Final = "secret"
WECOM_WS_URL: Final = "wss://openws.work.weixin.qq.com"

CONF_QQ_APP_ID: Final = "qq_app_id"
CONF_QQ_CLIENT_SECRET: Final = "qq_client_secret"
QQ_TOKEN_URL: Final = "https://bots.qq.com/app/getAppAccessToken"
QQ_API_BASE: Final = "https://api.sgroup.qq.com"
QQ_INTENTS: Final = (1 << 30) | (1 << 12) | (1 << 25)

CONF_DINGTALK_CLIENT_ID: Final = "dingtalk_client_id"
CONF_DINGTALK_CLIENT_SECRET: Final = "dingtalk_client_secret"

CONF_XIAOYI_AK: Final = "xiaoyi_ak"
CONF_XIAOYI_SK: Final = "xiaoyi_sk"
CONF_XIAOYI_AGENT_ID: Final = "xiaoyi_agent_id"
CONF_XIAOYI_WS_URL_1: Final = "xiaoyi_ws_url_1"
CONF_XIAOYI_WS_URL_2: Final = "xiaoyi_ws_url_2"
XIAOYI_DEFAULT_WS_URL_1: Final = "wss://hag.cloud.huawei.com/openclaw/v1/ws/link"
XIAOYI_DEFAULT_WS_URL_2: Final = "wss://116.63.174.231/openclaw/v1/ws/link"

# Inbox entity
INBOX_ENTITY_ID: Final = "sensor.epaper_im_inbox"
INBOX_OBJECT_ID: Final = "epaper_im_inbox"
ATTR_TEXT: Final = "text"
ATTR_SENDER: Final = "sender"
ATTR_CHANNEL: Final = "channel"
ATTR_TIME: Final = "time"
ATTR_VERSION: Final = "version"

# Services
SERVICE_PUSH_MESSAGE: Final = "push_message"
ATTR_MESSAGE: Final = "message"

STORE_KEY_INBOX: Final = "inbox"
STORE_VERSION: Final = 1
