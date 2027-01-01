# 墨水屏消息桥（IM → Home Assistant → 墨水屏）

把各个通信软件的来信统一收进 Home Assistant 暂存，墨水屏沿用「每小时/每分钟从 HA 取数据」的同一条 HTTP 通道，把最新一条消息自动写到文字留言板并显示。**屏幕显示策略（局刷/全刷、手动屏互斥、时钟刷新节拍）完全不变**——只是留言板的文字来源从网页手填变成了 HA 推送。

## 数据流

```
微信/飞书/企业微信/QQ/钉钉/小艺  ──推──▶  HA 集成 epaper_im_hub
                                              │ 收消息→暂存(版本号+1)
                                              │ sensor.epaper_im_inbox
                                              │   state    = 版本号
                                              │   text     = 最新留言
                                              │   sender/channel/time
                                              ▼
墨水屏(每分钟) ──POST /api/template──▶ HA  ──▶ 版本号变化？
                                              │ 是→写留言板→显示
                                              │ 否→什么都不做
```

关键点：

1. **设备复用天气的 HA 地址 + 令牌**，不新增一套配置。走的是 `POST /api/template`，和取天气数据完全一样的方式。
2. 版本号随每条新消息递增，且持久化（HA 重启、设备重启都不重置），所以重启不会重复刷同一条旧消息。
3. 支持 6 个平台；和 `cn_im_hub` 一样用各平台的官方 WebSocket/长连接入口，但**只做「收消息」这一件事**，不做 AI 对话、不回消息、不发图片，因此不需要配置 `agent_id`。

## 一、Home Assistant 侧

### 安装

插件仓库位于 `D:\code\ha_im_plugin\`，GitHub 地址 `https://github.com/songshupine/ha_im_plugin`，结构为：

```
<仓库根>/
  hacs.json
  README.md
  custom_components/epaper_im_hub/
    manifest.json
    ...
```

`hacs.json` 必须在**仓库根目录**（不是 `custom_components/epaper_im_hub/` 内）。

#### 方式一：Marketplace 从链接添加（HA 2026.11+，推荐）

HA 2026.11 起 HACS 已内置为 **Marketplace**，不再单独安装 HACS，入口在「设置 → Marketplace」。

1. 首次打开先勾选同意社区内容风险提示。
2. 右上角选 **「从链接添加」(Add from link)** → 填 `https://github.com/songshupine/ha_im_plugin`（或 `songshupine/ha_im_plugin`）→ 点 **添加**。
3. 若提示连接 GitHub，按显示的设备码到 `github.com/login/device` 授权；**授权成功后不会自动续做上一步添加**，需要回到「从链接添加」**再点一次「添加」**（若类型未自动识别，手动选「集成 / Integration」后再确认）。
4. 仓库出现在「已添加的链接」列表中后，点开仓库 → **安装** → 按提示重启 HA。
5. HA → 设置 → 设备与服务 → 添加集成 → 搜索「墨水屏消息桥」或 `epaper_im_hub`，配置各 IM 通道。

> 排错：若添加报 `repository_skipped`，说明之前校验失败被临时跳过，**重启 HA** 后重试；若网络无法访问 GitHub，可在「设置 → Marketplace → ⋮ → 下载来源」切换到中国社区镜像。若报其他原因，对话框与 HA 日志会给出具体校验错误。

#### 方式一（旧版）：HACS 自定义仓库（HA 2026.10 及更早）

1. HACS → 右上角「⋮」→ **自定义仓库** → 添加。
2. 仓库栏填 `https://github.com/songshupine/ha_im_plugin`，类别选 **集成（Integration）** → 添加。
3. HACS → 集成 → 找到「墨水屏消息桥 (IM → ESP32)」→ 下载/安装 → **重启 HA**。
4. HA → 设置 → 设备与服务 → 添加集成 → 搜索「墨水屏消息桥」或 `epaper_im_hub`。

#### 方式二：手动复制

把 `D:\code\ha_im_plugin\custom_components\epaper_im_hub\` 整个目录复制到 HA 配置目录下的 `custom_components/epaper_im_hub/`，重启 HA。

依赖：

- **默认零外部依赖**：企业微信、QQ、小艺只用 HA 自带的 `aiohttp`，装完即用。个人微信的扫码绑定需要 `segno>=1.6.6`（纯 Python 单文件二维码库，已声明在 `manifest.json`，HA 加载时自动安装）；即便安装失败，也会自动回退到手动填 token 模式，不会 500。
- **飞书 / 钉钉为可选**：需要 `lark-oapi` / `dingtalk-stream`，但已从 `manifest.json` 的 `requirements` 中移除，避免 HA 在打开配置向导前强制 pip 安装（云主机访问 PyPI 失败会导致「无法加载配置向导: 500」）。要启用这两个通道，需先手动把包装进 HA 的 Python 环境（如 Container：`docker exec homeassistant pip install lark-oapi dingtalk-stream`），重启 HA 后再在集成选项中添加对应通道；缺包时启用会报错并记入日志，不影响其他平台。

### 配置

`设置 → 设备与服务 → 添加集成 → 搜索「墨水屏消息桥」`。创建后再点该集成的「配置」添加通道。

| 平台 | 需要填写的凭据 | 获取方式 |
| --- | --- | --- |
| 个人微信 | **推荐扫码绑定**：添加通道选「个人微信 (ilink)」→ 弹出二维码 → 微信扫码并在手机上确认 → 点击「提交」即自动完成绑定（token/机器人 ID 自动保存）。二维码过期点击「提交」会自动换新码。也可手动填 `wechat_token`、`wechat_base_url`（默认即可）、`wechat_account_id` | 扫码走 ilink `get_bot_qrcode` 流程；token 与固件原 `wechat_bot.c` 使用的 ilink bot token 相同 |
| 飞书 | `app_id`、`app_secret` | 飞书开放平台创建企业自建应用，开通机器人能力、订阅 `im.message.receive_v1` 事件、用长连接接收 |
| 企业微信 | `bot_id`、`secret` | 企业微信「智能机器人」创建后获得，走 aibot WebSocket |
| QQ | `qq_app_id`、`qq_client_secret` | QQ 开放平台机器人，WebSocket 网关方式 |
| 钉钉 | `dingtalk_client_id`、`dingtalk_client_secret` | 钉钉开放平台创建应用，开启 Stream 模式 |
| 小艺 | `xiaoyi_ak`、`xiaoyi_sk`、`xiaoyi_agent_id`，两个 WS 地址默认即可 | 小艺开放平台 A2A 凭据 |

可添加多个通道，每个独立重连；某一路掉线不影响其它路。

### 验证

HA 开发者工具 → 状态，找到 `sensor.epaper_im_inbox`：

- `state` = 版本号（整数）
- `text` / `sender` / `channel` / `time` = 最新消息属性

给对应机器人发一条消息，版本号应 +1，`text` 变为刚发的内容。

### 手动推送（可选，便于测试）

开发者工具 → 动作 → 调用服务 `epaper_im_hub.push_message`：

```yaml
service: epaper_im_hub.push_message
data:
  message: 快递到了，门口鞋柜上
  sender: Home Assistant
  channel: automation
```

另有 `epaper_im_hub.clear_inbox` 用于清空暂存（版本号保持不变）。

## 二、设备（墨水屏）侧

### 配置

打开设备网页 `http://<设备>/weather`：

1. 天气源选 **HomeAssistant（内网桥）**；
2. 填写 **HA 内网地址** 和 **长期访问令牌**（这两项和取天气共用）；
3. 新增字段 **消息收件箱实体 ID** 填 `sensor.epaper_im_inbox`；
4. 保存。

> 该字段留空即关闭消息轮询。任意天气实体都可以为空——即使你不用 HA 天气、只用 HA 消息，也能正常工作（只要 `ha_url` + 令牌 + 消息实体三者齐全）。

### 行为

- 设备每分钟（与时钟局刷同一拍）用上面的 HA 地址/令牌 `POST /api/template` 读取消息。
- 版本号不变 → 不做任何动作。
- 版本号递增且文本非空 → 覆盖文字留言板的文字，并立即触发一次显示（走现有 `message_board_show_queued()`，显示策略与网页点「显示」一致）。
- 低功耗休眠期间（WiFi 挂起）自动跳过拉取，不影响省电。

网页 `http://<设备>/message` 顶部新增了「IM 消息来源」面板：

- 显示连接状态、最新版本号与时间；
- 「立即同步」按钮可手动拉取一次（不受分钟节拍限制）。

### 与旧微信轮询的关系

设备端 `wechat_bot.c` 的 `WX_DISABLED=1`，本来就已经不建长轮询任务、不把来信上屏。消息来源现在统一由 HA 消息桥承担。如果你仍需用网页绑定个人微信，那套绑定/状态接口保留不变，只是不再由设备直接轮询。

## 三、代码位置

| 文件 | 作用 |
| --- | --- |
| `D:\code\ha_im_plugin\custom_components\epaper_im_hub\` | HA 集成：6 平台收消息 + 版本化暂存 + sensor 实体 + 服务（独立 GitHub 仓库 `songshupine/ha_im_plugin`） |
| `main/ha_message.c/.h` | 设备端：分钟轮询、版本比较、写留言板、触发显示 |
| `main/ha_bridge.c/.h` | 新增 `ha_bridge_fetch_message()`：复用天气的 `/api/template` 通道取消息 JSON |
| `main/weather.c/.h` | `weather_config_t` 新增 `ha_msg_entity` 字段及 NVS 持久化 |
| `main/clock_display.c` | 分钟 tick 里请求消息轮询 |
| `main/app_main.c` | 初始化消息桥 |
| `main/http_app.c` | `/ha_message_status`、`/ha_message_sync` 接口；天气配置 JSON 增加消息实体字段 |
| `web/weather.html` | 新增消息实体 ID 输入框 |
| `web/message.html` | 新增 IM 来源状态与「立即同步」 |

## 四、注意事项

- **消息网关的单点依赖**：所有 IM 都先到 HA，HA 宕机期间消息会堆积在平台侧（各平台重连后会重新推送），设备端不显示新消息但原有留言保持。
- **实时性**：最长约 1 分钟延迟（受设备分钟节拍限制）。
- **文本长度**：单条消息按 500 字符截断（与留言板 `MSG_MAX_LEN` 一致）；多行消息用 `\n` 拼接，渲染由现有留言板负责。
- **每次新消息都会触发一次屏幕刷新**：如果你不想被频繁打扰，可在 HA 侧用自动化过滤（只在关心的会话/关键词时调用 `push_message`），或者在 HA 里不启用对应平台、只手动推送。
