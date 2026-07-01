# Roborock Washer HomeAssistant 集成

将石头科技（Roborock）洗衣机接入 HomeAssistant，实现设备状态实时监控和远程控制。

本集成通过逆向石头科技 App 的通信协议，直接对接 Roborock 云端 API 和 MQTT 推送服务，无需官方 HomeKit 或第三方桥接。支持多国家/地区登录、MQTT 加密帧实时状态推送、HTTP+MQTT 双通道设备控制，以及基于 React Native 插件 Bundle 动态解析的 DP 协议自动适配。

理论上通过插件适配可以支持所有石头设备,但是石头的扫地机器人相关产品应该支持推送到米家使用,应该就不需要ha插件来适配了.

## 功能特性

实时状态监控：通过 MQTT 加密二进制帧接收设备状态推送，包括洗涤状态、剩余时间、错误码、门锁状态等，延迟低至秒级。

双通道设备控制：HTTP API 和 MQTT 加密帧两条控制通道互为备选。启动命令（DP 200）走 MQTT 优先路径（固件要求），普通控制命令走 HTTP 优先 + MQTT 备选路径。

多国家/地区支持：覆盖全球 177 个国家，根据选择的国家自动切换服务器集群（中国大陆 cniot、欧洲 euiot、美洲 usiot、俄罗斯 ruiot），联动手机区号、请求语言和插件解析语言。

RN 插件动态解析：从石头科技 App 的 React Native 插件 Bundle（`index.ios.bundle`）中提取 DP 协议常量（程序枚举、状态枚举、模式枚举、错误码定义等），自动驱动实体创建。插件不可用时回退到内置静态定义。

组合启动命令：启动洗涤时自动批量发送当前模式、程序及所有可选参数（水温、转速、漂洗、浸泡、烘干模式等），模拟 App 的 `DPM.startWith` 行为。

Token 自动管理：会话缓存到 HA Store，401 响应自动触发重新登录和密钥协商，无需手动干预。

错误码可读映射：从插件 Bundle 解析完整的设备错误码定义（30 种洗衣机/干衣机错误 + 7 种洗烘联动错误），以用户选择的语言显示错误标题和详细排查说明。

实体筛选：可在选项流程中按设备逐个勾选/禁用特定实体，灵活控制接入的实体范围。

## 系统要求

HomeAssistant 2024.1.0 或更高版本

HACS 1.32.0 或更高版本

Python 依赖（HA 自动安装）：

- `paho-mqtt>=1.6.1` — MQTT 客户端
- `pycryptodome>=3.19.0` — AES 加解密 + RSA 签名验证

## 安装

### 方式一：通过 HACS 安装（推荐）

[![通过HACS添加集成](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ndwzy&repository=roborock_washer_ha&category=integration)

1. 打开 HACS → 集成 → 右上角菜单 → 自定义仓库
2. 添加仓库地址 `https://github.com/ndwzy/roborock_washer_ha`，类别选择「集成」
3. 在 HACS 搜索「Roborock Washer」，点击下载
4. 重启 HomeAssistant
5. 进入 设置 → 设备与服务 → 添加集成 → 搜索「Roborock Washer」

### 方式二：手动安装

1. 将 `custom_components/roborock_washer/` 目录复制到 HA 配置目录下的 `custom_components/` 文件夹中
2. 确保 `plugins/` 目录（含 `index.ios.bundle`）位于集成目录下
3. 重启 HomeAssistant
4. 进入 设置 → 设备与服务 → 添加集成 → 搜索「Roborock Washer」

### 插件文件说明

集成依赖石头科技 App 的 RN 插件 Bundle 来解析 DP 协议常量。插件文件应放在集成目录下的 `plugins/` 文件夹中：

```
custom_components/roborock_washer/
└── plugins/
    └── 8f1d582973de4e41a73fc2ea305e17da/
        ├── index.ios.bundle        # React Native JS Bundle（约 10MB）
        ├── index.ios.bundle.sign   # RSA-2048 签名
        └── assets/                  # 图片/PAG 动画资源
```

目前已经默认继承洗衣机的最新插件,如果插件文件不存在，集成仍可正常工作，但会使用内置的静态 DP 定义作为回退（程序和状态枚举可能不完整）。

## 配置

### 添加集成

[![添加集成](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=roborock_washer)

在 HA 中添加集成后，按以下步骤配置：

第一步 — 账号登录：选择国家/地区，输入手机号、密码和客户端 ID。国家选择后自动联动手机区号、登录域名和插件解析语言。客户端 ID 需要通过抓包工具（如 Stream、Charles、mitmproxy）从石头科技 App 的登录请求头中提取 `header_clientid` 字段值填入，服务器仅信任已登录过的客户端 ID，使用其他 ID 会触发短信二次验证导致登录失败。

第二步 — 设备发现与选择：集成自动发现账号下绑定的洗衣机设备，以「名称 (型号) - 在线状态」格式列出。在线设备默认勾选，离线设备需手动勾选。

配置完成后，集成会自动加载插件、启动 MQTT 监听并创建实体。

### 国家/地区选择

石头科技在全球部署了四套独立的服务器集群，选择国家后自动切换：

- 中国大陆（CN）→ `cniot.roborock.com`
- 欧洲/中东/非洲/其余亚太（EU）→ `euiot.roborock.com`，覆盖 145 个国家
- 美洲/部分亚太（US）→ `usiot.roborock.com`，覆盖 30 个国家（含港澳台、日韩、东南亚）
- 俄罗斯（RU）→ `ruiot.roborock.com`

需要注意的是，中国香港、中国澳门、中国台湾、日本、韩国、泰国、越南、马来西亚、菲律宾、印度尼西亚、缅甸、新西兰均属于 US 区域，而非 EU 或 CN。国家→区域的映射通过 Roborock 服务端 API 动态获取，内置回退表作为备选。

### 选项流程

集成添加后，点击「配置」按钮可进入选项设置，包含四个子菜单：

账号设置：修改国家/手机号/密码/client_id，提交后验证新凭据并重新登录。

设备筛选：添加或移除已接入的设备。

实体筛选：先选择设备，再勾选/取消该设备下的特定实体（传感器、选择器、开关、数值、按钮）。

插件管理：开启/关闭插件签名验证。

## 实体列表

每台设备接入后会创建以下实体：

### 传感器（Sensor）

| 实体 | DP | 说明 |
|------|-----|------|
| 设备状态 | 203 | 洗衣机当前运行状态（待机、洗涤中、漂洗中、脱水中、烘干中等 20 种状态） |
| 剩余时间 | 218 | 洗涤程序剩余时间（分钟），带 DURATION 设备类别 |
| 错误码 | 220 | 当前错误码，通过插件 DeviceErrors 映射为可读标题，详细排查说明放入属性 |
| 洗烘联动错误 | 265 | 洗烘联动启动时的错误信息（7 种情况） |
| 门锁状态 | 219 | 洗衣机门锁开闭状态 |

### 选择器（Select）

| 实体 | DP | 说明 |
|------|-----|------|
| 洗涤模式 | 204 | 洗涤/洗烘/烘干/护理 |
| 洗涤程序 | 205 | 58 种程序（混合洗、快洗、除菌、羊毛、羽绒、真丝等） |
| 水温 | 207 | 冷水/低温/中温/高温/最高/20度/超高温 |
| 漂洗次数 | 208 | 0-5 次 |
| 转速 | 209 | 转速1-7 |
| 烘干模式 | 210 | 无/快速/熨烫/储藏 |
| 浸泡 | 233 | 无浸泡/低/中/高/最长/30分钟 |
| 烘干护理 | 244 | 柔软/标准 |
| 烘干方法 | 256 | 方法1-3 |
| 蒸汽量 | 257 | 无/低/中/高/最高 |

选择器选项列表优先从插件 Bundle 解析的枚举 + `roborock.wm.json` 中文描述构建，插件不可用时回退到内置枚举定义。

### 开关（Switch）

| 实体 | DP | 说明 |
|------|-----|------|
| 童锁 | 206 | 童锁开关 |
| 自动投放洗涤剂 | 211 | 洗涤剂自动投放开关 |
| 自动投放柔顺剂 | 212 | 柔顺剂自动投放开关 |
| 提示音 | 223 | 提示音开关 |
| UV 杀菌 | 228 | UV 杀菌灯开关 |
| 静音模式 | 240 | 静音模式开关 |
| 洗烘联动 | 255 | 洗烘联动开关 |
| 离子除味 | 258 | 离子除味开关 |

### 数值（Number）

| 实体 | DP | 说明 |
|------|-----|------|
| 预约时间 | 217 | 预约启动时间，范围 0-1440 分钟（24 小时），步进 10 分钟，滑块模式 |

### 按钮（Button）

| 实体 | DP | 说明 |
|------|-----|------|
| 启动 | 200+204+205+可选 | 组合启动命令，MQTT 优先发送 |
| 停止 | 200=0 | 停止洗涤 |
| 暂停 | 201=1 | 暂停洗涤 |
| 继续 | 201=0 | 从暂停恢复 |
| 关机 | 202=1 | 关闭洗衣机 |

启动按钮发送的组合命令包含 DP 200（启动）、DP 204（当前模式）、DP 205（当前程序），以及设备 DP 缓存中所有非空的可选参数（水温、转速、漂洗、浸泡、烘干模式等），模拟 App 的 `DPM.startWith` 批量发送行为。

## 架构概述

### 数据流

```
Roborock Cloud API
    │
    ├── HTTP API (Hawk Auth) ──→ RoborockClient ──→ 设备控制
    │                              │
    └── MQTT (SSL:443, 加密帧) ──→ RoborockMQTTClient ──→ 状态推送
                                      │
                                      ▼
                           HA Event Bus (事件总线)
                           ├── device_data_changed ──→ 实体状态更新
                           ├── device_control ──────→ 命令发送
                           └── gateway_status ──────→ 在线状态变更
                                      │
                    ┌─────────────────┼──────────────────┐
                    ▼                 ▼                  ▼
               Sensor            Select/Switch      Number/Button
                                      ↑
                                      │ 实体定义来源
                              PluginLoader
                              (Bundle 解析 → DP 枚举常量)
```

### 核心模块

`core/client.py` — IoT 统一客户端，整合登录、设备发现、HTTP 控制、MQTT 管理、插件加载。处理 Hawk HMAC-SHA256 签名、时间偏移校正、401 自动重试。

`core/mqtt_client.py` — MQTT 客户端，处理 SSL/TLS 连接、二进制帧解析（PV + Seq + Nonce + Timestamp + Protocol + Data + CRC32）、AES 加解密（支持 PV "1.0"/"A01"/"B01" 三种版本）、paho-mqtt 线程与 HA 事件循环集成。

`core/crypto.py` — 加密工具，包括 AES-128-CBC 加解密、密钥协商、Hawk 签名生成、Mercy Header 构造、会话缓存管理。

`core/plugin_loader.py` — 插件加载器，从 `index.ios.bundle` 中通过正则匹配提取 DP 枚举常量（DPProgram、DPStatus、DPMode）、DPM 方法列表、错误码定义，支持 HA Store 缓存和 MD5 校验。

`core/attribute.py` — DP 属性映射器，将 DP 数据点映射到 HA 平台实体（sensor/select/switch/number），三级优先级：插件 Bundle + roborock.wm.json > 服务端 Schema > 内置静态定义。

`core/device.py` — 设备模型，管理设备元数据、DP 状态缓存、属性列表和插件引用。

`core/country_config.py` — 国家配置，联动手机区号、登录域名、插件解析语言，支持从服务端 API 动态获取 177 国映射。

`core/dp_definitions.py` — DP 定义回退模块，从 JS 插件移植的 60+ DP ID 和枚举常量，作为插件不可用时的静态回退。


## 目录结构

```
custom_components/roborock_washer/
├── manifest.json              # HA 集成清单
├── hacs.json                  # HACS 配置
├── __init__.py                # 入口：登录、设备发现、MQTT 监听、事件注册
├── const.py                   # 常量定义（domain、平台、事件名、配置字段）
├── config_flow.py             # 配置流程和选项流程
├── entity.py                  # 抽象实体基类
├── sensor.py                  # 传感器实体（5 个）
├── select.py                  # 选择器实体（动态生成，最多 10 个）
├── switch.py                  # 开关实体（动态生成，最多 8 个）
├── number.py                  # 数值实体（预约时间）
├── button.py                  # 按钮实体（5 个）
├── helpers.py                 # 工具函数
├── strings.json               # HA UI 文案
├── translations/
│   ├── en.json                # 英文翻译
│   └── zh-Hans.json           # 简体中文翻译
├── plugins/                   # RN 插件存放目录
│   └── 8f1d582973de4e41a73fc2ea305e17da/
│       ├── index.ios.bundle
│       ├── index.ios.bundle.sign
│       └── assets/
└── core/
    ├── __init__.py
    ├── client.py              # IoT 客户端
    ├── mqtt_client.py         # MQTT 客户端
    ├── crypto.py              # 加密工具
    ├── device.py              # 设备模型
    ├── attribute.py           # DP 属性解析器
    ├── event.py               # 事件总线封装
    ├── dp_definitions.py      # DP 定义回退
    ├── country_config.py      # 国家配置
    └── plugin_loader.py       # 插件加载器
```

## 常见问题

MQTT 连接失败怎么办？ 集成会自动降级为仅 HTTP 控制模式（无实时状态推送）。MQTT 使用 SSL/TLS 连接，首次尝试验证证书，超时后降级为不验证证书（仍加密）。paho-mqtt 内置指数退避自动重连（5-60 秒）。检查网络是否可访问 `mqtt-cn.roborock.com:443`（或对应区域的 MQTT 地址）。

登录失败提示「需要二次验证」？ 这是因为服务器不认识当前使用的客户端 ID。石头科技服务器仅信任曾经通过 App 成功登录过的客户端 ID，陌生 ID 会触发短信二次验证（错误码 2031）。解决方法：通过抓包工具（如 Stream、Charles、mitmproxy）从石头科技 App 的任意登录请求头中提取 `header_clientid` 字段值，填入配置页面的「客户端 ID」中即可。

登录失败提示「账号或密码错误」？ 确认国家选择正确——不同国家对应不同的服务器集群。中国大陆账号选 CN，海外账号选对应国家。手机号不带国家码前缀（如中国大陆号码输入 `13800138000`，不需要 `86` 前缀）。

选择器选项不完整或显示英文名？ 这通常是因为插件 Bundle 未加载。检查 `plugins/` 目录下是否有 `index.ios.bundle` 文件。插件不可用时回退到内置静态定义，程序和状态枚举可能不完整。

启动按钮没反应？ 启动命令通过 MQTT 发送（固件要求），如果 MQTT 未连接则回退到 HTTP API。请先确认 MQTT 连接状态正常。启动时会批量发送当前模式和程序，确保这两个参数已在 HA 中正确设置。

实体状态不更新？ 实体通过事件驱动更新（非轮询），依赖 MQTT 推送。如果 MQTT 断开，状态不会更新直到重连。MQTT 重连后会自动刷新所有设备状态。可在 HA 日志中搜索 `MQTT 连接状态变更` 查看连接事件。

HA 和手机 App 同时使用会冲突吗？ 不会。集成使用用户提供的 `client_id`（与 App 相同），MQTT 连接使用不同的 clientId，不会踢掉手机 App 的连接。同一账号支持多设备同时在线。

## 技术说明

插件 Bundle 约 10MB，正则解析耗时约 1-3 秒，通过 `async_add_executor_job` 在后台线程执行，不阻塞 HA 事件循环。解析结果缓存到 HA Store，后续启动通过 Bundle MD5 校验决定是否重新解析。

## 免责声明

本集成仅供个人学习使用，严禁用于任何商业用途，包括但不限于销售、捆绑销售、付费服务、二次开发后商业分发等。使用本集成需要自担风险，开发者不对因使用本集成导致的任何直接或间接损失负责，包括但不限于设备损坏、账号封禁、数据丢失、服务中断等。请遵守当地法律法规和石头科技的用户协议，若官方提出异议，本项目将立即停止维护和分发。
