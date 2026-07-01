# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 常量定义。

本模块定义集成所需的所有常量，包括域名、平台列表、事件名称、
默认参数、存储路径等。这些常量在整个集成中被各模块引用。
"""

# ==================== 集成域名 ====================

DOMAIN = "roborock_washer"

# 集成名称（用于 HA UI 展示）
NAME = "Roborock Washer"

# 集成版本
VERSION = "1.0.0"

# ==================== HA 平台 ====================

from homeassistant.components.sensor import SensorEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.number import NumberEntity
from homeassistant.components.button import ButtonEntity

PLATFORMS = [
    "sensor",
    "select",
    "switch",
    "number",
    "button",
]

# ==================== 事件名称 ====================

EVENT_DEVICE_DATA_CHANGED = f"{DOMAIN}_device_data_changed"
EVENT_DEVICE_CONTROL = f"{DOMAIN}_device_control"
EVENT_GATEWAY_STATUS = f"{DOMAIN}_gateway_status"

# ==================== 存储路径 ====================

# 会话缓存存储路径
STORAGE_SESSION = f"{DOMAIN}_session"

# 插件缓存存储路径前缀
STORAGE_PLUGIN_PREFIX = f"{DOMAIN}_plugin_"

# ==================== 会话管理 ====================

# Roborock 没有 refresh_token 机制，服务端过期后返回 401
# 不设主动 TTL，仅在请求收到 401 时被动触发重新登录/重新协商密钥
# （与 APP 的 logoutWhenTokenInvalid 行为一致）

# ==================== MQTT 默认参数 ====================

# MQTT 重连延迟范围（秒）
MQTT_RECONNECT_DELAY_MIN = 5
MQTT_RECONNECT_DELAY_MAX = 60

# MQTT Keepalive（秒）
MQTT_KEEPALIVE = 60

# ==================== App 版本信息 ====================

APP_VERSION = "4.66.02"
PHONE_MODEL = "iPhone14,4"
PHONE_SYSTEM = "iOS"
USER_AGENT = f"com.roborock.smart/{APP_VERSION}_10 (iPhone14,4; iOS 15.4.1; Scale/3.00)"

# ==================== API 版本 ====================

IOT_SDK_VERSION = "3.4.0_5_09"
APP_NAME = "com.roborock.smart"

# 用户协议版本
USER_AGREEMENT_VERSION = "16.0"
PRIVACY_POLICY_VERSION = "18.0"

# ==================== 配置字段名称 ====================

CONF_COUNTRY = "country"
CONF_MOBILE = "mobile"
CONF_PASSWORD = "password"
CONF_CLIENT_ID = "client_id"
CONF_SELECTED_DEVICES = "selected_devices"
CONF_VERIFY_SIGNATURE = "verify_signature"
CONF_DISABLED_ENTITIES = "disabled_entities"

# Options Flow 菜单标识
OPTION_ACCOUNT = "account"
OPTION_DEVICES = "devices"
OPTION_ENTITIES = "entities"
OPTION_PLUGIN = "plugin"
