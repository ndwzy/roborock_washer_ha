# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 事件总线封装。

本模块提供 HA 事件总线的辅助函数，用于在 MQTT 客户端、
控制逻辑和实体之间传递设备状态更新和控制命令。

事件类型：
    EVENT_DEVICE_DATA_CHANGED: 设备 DPS 数据变更
        data: {"duid": str, "dps": {dp_id: value}}
    EVENT_DEVICE_CONTROL: 设备控制命令
        data: {"duid": str, "command": {dp_id: value}}
    EVENT_GATEWAY_STATUS: 网关/MQTT 连接状态
        data: {"status": "online"|"offline", "duids": [str]}
"""

import logging
from typing import Any, Callable

from homeassistant.core import HomeAssistant, Event, callback
from homeassistant.helpers.event import async_track_point_in_time

from ..const import (
    EVENT_DEVICE_DATA_CHANGED,
    EVENT_DEVICE_CONTROL,
    EVENT_GATEWAY_STATUS,
)

_LOGGER = logging.getLogger(__name__)


def fire_data_changed(hass: HomeAssistant, duid: str, dps: dict) -> None:
    """发出设备数据变更事件。

    当 MQTT 收到 DPS 更新后调用此函数，通过事件总线通知各实体更新状态。

    Args:
        hass: HomeAssistant 实例
        duid: 设备唯一标识符
        dps: DP 状态字典，如 {"203": 4, "205": 2}
    """
    hass.bus.fire(EVENT_DEVICE_DATA_CHANGED, {"duid": duid, "dps": dps})


def fire_control_command(hass: HomeAssistant, duid: str, command: dict) -> None:
    """发出设备控制命令事件。

    实体调用此函数发送控制命令，__init__.py 中注册监听后
    通过 HTTP API 或 MQTT 发送到设备。

    Args:
        hass: HomeAssistant 实例
        duid: 设备唯一标识符
        command: DP 控制命令字典，如 {"200": 1} 表示启动
    """
    hass.bus.fire(EVENT_DEVICE_CONTROL, {"duid": duid, "command": command})


def fire_gateway_status(hass: HomeAssistant, status: str, duids: list = None) -> None:
    """发出网关/MQTT 连接状态事件。

    Args:
        hass: HomeAssistant 实例
        status: 连接状态 "online" 或 "offline"
        duids: 受影响的设备 DUID 列表
    """
    hass.bus.fire(EVENT_GATEWAY_STATUS, {"status": status, "duids": duids or []})


@callback
def listen_data_changed(
    hass: HomeAssistant, callback_fn: Callable[[Event], Any]
) -> Callable[[], None]:
    """注册设备数据变更事件监听。

    实体在 async_added_to_hass 中调用此函数注册监听，
    返回取消监听的回调函数。

    Args:
        hass: HomeAssistant 实例
        callback_fn: 事件回调函数，接收 Event 参数

    Returns:
        取消监听的回调函数
    """
    return hass.bus.async_listen(EVENT_DEVICE_DATA_CHANGED, callback_fn)


@callback
def listen_control_command(
    hass: HomeAssistant, callback_fn: Callable[[Event], Any]
) -> Callable[[], None]:
    """注册设备控制命令事件监听。

    __init__.py 中注册此监听，收到命令后通过 HTTP API 发送到设备。

    Args:
        hass: HomeAssistant 实例
        callback_fn: 事件回调函数

    Returns:
        取消监听的回调函数
    """
    return hass.bus.async_listen(EVENT_DEVICE_CONTROL, callback_fn)


@callback
def listen_gateway_status(
    hass: HomeAssistant, callback_fn: Callable[[Event], Any]
) -> Callable[[], None]:
    """注册网关状态事件监听。

    Args:
        hass: HomeAssistant 实例
        callback_fn: 事件回调函数

    Returns:
        取消监听的回调函数
    """
    return hass.bus.async_listen(EVENT_GATEWAY_STATUS, callback_fn)
