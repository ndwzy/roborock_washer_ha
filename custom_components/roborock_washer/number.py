# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 数值实体。

实现数值型控制实体：

数值实体列表：
    - 预约时间数值实体（DP 217，范围 0-1440 分钟）
"""

import logging
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.const import UnitOfTime

from .const import DOMAIN, CONF_DISABLED_ENTITIES
from .core.device import RoborockDevice
from .core.dp_definitions import WasherDP
from .entity import RoborockEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """设置数值平台。

    为每个设备创建预定义的数值实体。

    Args:
        hass: HomeAssistant 实例
        config_entry: 配置条目
        async_add_entities: 添加实体的回调
    """
    devices = hass.data[DOMAIN]["devices"]
    disabled_entities = set(config_entry.options.get(CONF_DISABLED_ENTITIES, []))
    entities = []

    for device in devices:
        uid = f"{device.duid}_preset"
        if uid not in disabled_entities:
            entities.append(PresetNumber(device))

    async_add_entities(entities)


class PresetNumber(RoborockEntity, NumberEntity):
    """预约时间数值实体（DP 217）。

    设置洗衣机预约启动时间，范围 0-1440 分钟（24 小时）。
    0 表示取消预约。
    """

    _attr_icon = "mdi:clock-start"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.SLIDER

    def __init__(self, device: RoborockDevice):
        """初始化预约时间数值实体。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._dp_id = WasherDP.PRESET
        self._attr_unique_id = f"{device.duid}_preset"
        self._attr_name = f"{device.name} 预约时间"
        self._attr_native_min_value = 0
        self._attr_native_max_value = 1440
        self._attr_native_step = 10

    def _update_state(self):
        """从设备 DP 缓存更新当前值。"""
        val = self._get_dp_value(self._dp_id)
        if val is None:
            self._attr_native_value = 0
            return
        try:
            self._attr_native_value = int(val)
        except (ValueError, TypeError):
            self._attr_native_value = 0

    def set_native_value(self, value: float) -> None:
        """设置预约时间。

        Args:
            value: 预约时间（分钟）
        """
        self._send_command({self._dp_id: int(value)})
