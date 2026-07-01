# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 传感器实体。

实现只读传感器实体，展示设备状态信息：

传感器列表：
    - 设备状态传感器（DP 203，通过插件 DPStatus 映射状态名称）
    - 剩余时间传感器（DP 218，分钟）
    - 错误码传感器（DP 220，通过插件 DeviceErrors 映射为可读标题，详细说明放入属性）
    - 洗烘联动启动错误传感器（DP 265）
    - 门锁状态传感器（DP 219）
"""

import logging
from typing import Any, Optional

from homeassistant.components.sensor import (
    SensorEntity,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.const import UnitOfTime

from .const import DOMAIN, CONF_DISABLED_ENTITIES
from .core.device import RoborockDevice
from .core.dp_definitions import WasherDP, DPStatus, FALLBACK_DRYER_START_ERRORS
from .entity import RoborockEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """设置传感器平台。

    为每个设备创建传感器实体并添加到 HA。

    Args:
        hass: HomeAssistant 实例
        config_entry: 配置条目
        async_add_entities: 添加实体的回调
    """
    devices = hass.data[DOMAIN]["devices"]
    disabled_entities = set(config_entry.options.get(CONF_DISABLED_ENTITIES, []))
    entities = []

    for device in devices:
        uid = f"{device.duid}_status"
        if uid not in disabled_entities:
            entities.append(StatusSensor(device))
        uid = f"{device.duid}_time_left"
        if uid not in disabled_entities:
            entities.append(TimeLeftSensor(device))
        uid = f"{device.duid}_error"
        if uid not in disabled_entities:
            entities.append(ErrorSensor(device))
        uid = f"{device.duid}_dryer_start_error"
        if uid not in disabled_entities:
            entities.append(DryerStartErrorSensor(device))
        uid = f"{device.duid}_door_lock"
        if uid not in disabled_entities:
            entities.append(DoorLockSensor(device))

    async_add_entities(entities)


class StatusSensor(RoborockEntity, SensorEntity):
    """设备状态传感器（DP 203）。

    显示洗衣机当前运行状态，如待机、洗涤中、漂洗中、脱水中等。
    状态名称优先从插件 DPStatus 枚举映射获取，回退到内置定义。
    """

    _attr_icon = "mdi:washing-machine"

    def __init__(self, device: RoborockDevice):
        """初始化状态传感器。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_status"
        self._attr_name = f"{device.name} 状态"

    def _update_state(self):
        """从设备 DP 缓存更新状态。"""
        status_val = self._get_dp_value(WasherDP.STATUS)
        if status_val is None:
            self._attr_native_value = "未知"
            return
        self._attr_native_value = self._device.get_status_name()

        # 额外属性
        self._attr_extra_state_attributes = {
            "status_code": status_val,
        }


class TimeLeftSensor(RoborockEntity, SensorEntity):
    """剩余时间传感器（DP 218）。

    显示洗涤程序剩余时间，单位为分钟。
    """

    _attr_icon = "mdi:timer-sand"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, device: RoborockDevice):
        """初始化剩余时间传感器。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_time_left"
        self._attr_name = f"{device.name} 剩余时间"

    def _update_state(self):
        """从设备 DP 缓存更新状态。"""
        time_left = self._get_dp_value(WasherDP.TIME_LEFT)
        if time_left is None:
            self._attr_native_value = None
            return
        try:
            self._attr_native_value = int(time_left)
        except (ValueError, TypeError):
            self._attr_native_value = None


class ErrorSensor(RoborockEntity, SensorEntity):
    """错误码传感器（DP 220）。

    显示洗衣机当前错误码，通过插件 DeviceErrors 映射为可读标题。
    错误详细说明放入 extra_state_attributes。

    无错误时状态为"无错误"。
    """

    _attr_icon = "mdi:alert-circle"

    def __init__(self, device: RoborockDevice):
        """初始化错误码传感器。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_error"
        self._attr_name = f"{device.name} 错误码"

    def _update_state(self):
        """从设备 DP 缓存更新状态。"""
        error_code = self._get_dp_value(WasherDP.ERROR)

        if not error_code or error_code == 0:
            self._attr_native_value = "无错误"
            self._attr_extra_state_attributes = {}
            return

        # 通过插件或内置定义获取错误描述
        error_desc = self._device.get_error_description()
        self._attr_native_value = error_desc.get("title", f"错误码 {error_code}")

        self._attr_extra_state_attributes = {
            "error_code": error_code,
            "error_detail": error_desc.get("detail", ""),
        }


class DryerStartErrorSensor(RoborockEntity, SensorEntity):
    """洗烘联动启动错误传感器（DP 265）。

    显示洗烘联动启动时的错误信息。
    """

    _attr_icon = "mdi:tumble-dryer"

    def __init__(self, device: RoborockDevice):
        """初始化洗烘联动错误传感器。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_dryer_start_error"
        self._attr_name = f"{device.name} 洗烘联动错误"

    def _update_state(self):
        """从设备 DP 缓存更新状态。"""
        error_code = self._get_dp_value(WasherDP.START_DRYER_ERROR)

        if not error_code or error_code == 0:
            self._attr_native_value = "无错误"
            self._attr_extra_state_attributes = {}
            return

        # 优先从插件获取错误描述，回退到内置定义
        error_info = None
        if self._device.plugin_data and self._device.plugin_data.dryer_start_errors:
            error_info = self._device.plugin_data.dryer_start_errors.get(error_code)
        if not error_info:
            error_info = FALLBACK_DRYER_START_ERRORS.get(error_code)

        if error_info:
            self._attr_native_value = error_info.get("title", f"错误码 {error_code}")
        else:
            self._attr_native_value = f"错误码 {error_code}"

        self._attr_extra_state_attributes = {
            "error_code": error_code,
        }


class DoorLockSensor(RoborockEntity, SensorEntity):
    """门锁状态传感器（DP 219）。

    显示洗衣机门锁的开闭状态。
    """

    _attr_icon = "mdi:door"

    def __init__(self, device: RoborockDevice):
        """初始化门锁状态传感器。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_door_lock"
        self._attr_name = f"{device.name} 门锁状态"

    def _update_state(self):
        """从设备 DP 缓存更新状态。"""
        door_val = self._get_dp_value(WasherDP.DOOR_LOCK)

        if door_val is None:
            self._attr_native_value = "未知"
            return

        if door_val == 1 or door_val is True:
            self._attr_native_value = "已锁定"
        elif door_val == 0 or door_val is False:
            self._attr_native_value = "已解锁"
        else:
            self._attr_native_value = str(door_val)
