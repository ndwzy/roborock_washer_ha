# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 开关实体。

实现布尔型控制实体。

开关列表（从设备属性动态构建，插件不可用时回退到内置定义）：
    - 童锁开关（DP 206）
    - 自动投放洗涤剂开关（DP 211）
    - 自动投放柔顺剂开关（DP 212）
    - 提示音开关（DP 223）
    - UV 杀菌灯开关（DP 228）
    - 静音模式开关（DP 240）
    - 洗烘联动开关（DP 255）
    - 离子除味开关（DP 258）
"""

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, CONF_DISABLED_ENTITIES
from .core.device import RoborockDevice
from .core.dp_definitions import WasherDP, DP_PLATFORM_MAP, FALLBACK_SWITCH_DPS
from .entity import RoborockEntity

_LOGGER = logging.getLogger(__name__)


# 开关实体回退配置：(dp_id, 名称, 图标)
# 当设备属性中没有 switch 类型时使用此列表
_FALLBACK_SWITCH_CONFIGS = [
    (WasherDP.CHILD_LOCK, "童锁", "mdi:lock"),
    (WasherDP.AUTO_DETERGENT, "自动投放洗涤剂", "mdi:washing-machine"),
    (WasherDP.AUTO_SOFTENER, "自动投放柔顺剂", "mdi:washing-machine"),
    (WasherDP.SOUND, "提示音", "mdi:volume-high"),
    (WasherDP.UV_LIGHT, "UV 杀菌", "mdi:uv-lamp"),
    (WasherDP.SILENT_MODE_ON, "静音模式", "mdi:volume-off"),
    (WasherDP.WASH_DRY_LINKED, "洗烘联动", "mdi:tumble-dryer"),
    (WasherDP.ION_DEODORIZATION, "离子除味", "mdi:air-filter"),
]


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """设置开关平台。

    优先从设备属性列表中筛选 switch 类型属性创建开关实体；
    若设备属性中无 switch 类型（插件未加载），回退到内置配置列表。

    Args:
        hass: HomeAssistant 实例
        config_entry: 配置条目
        async_add_entities: 添加实体的回调
    """
    devices = hass.data[DOMAIN]["devices"]
    disabled_entities = set(config_entry.options.get(CONF_DISABLED_ENTITIES, []))
    entities = []

    for device in devices:
        # 优先从设备属性列表中筛选 switch 类型
        switch_attrs = [
            attr for attr in device.attributes
            if attr.platform == "switch"
        ]

        if switch_attrs:
            for attr in switch_attrs:
                uid = f"{device.duid}_{attr.dp_id}"
                if uid not in disabled_entities:
                    entities.append(RoborockSwitch(device, attr.dp_id, attr.name, attr.icon))
        else:
            # 回退到内置配置
            for dp_id, name, icon in _FALLBACK_SWITCH_CONFIGS:
                uid = f"{device.duid}_{dp_id}"
                if uid not in disabled_entities:
                    entities.append(RoborockSwitch(device, str(dp_id), name, icon))

    async_add_entities(entities)


class RoborockSwitch(RoborockEntity, SwitchEntity):
    """石头洗衣机开关实体。

    控制布尔型 DP（0/1 开关）。
    """

    def __init__(self, device: RoborockDevice, dp_id: str,
                 name: str, icon: str):
        """初始化开关实体。

        Args:
            device: 关联的设备实例
            dp_id: DP ID 字符串
            name: 实体显示名称
            icon: MDI 图标名称
        """
        super().__init__(device)
        self._dp_id = dp_id
        self._attr_unique_id = f"{device.duid}_{dp_id}"
        self._attr_name = f"{device.name} {name}"
        self._attr_icon = icon

    def _update_state(self):
        """从设备 DP 缓存更新开关状态。"""
        val = self._get_dp_value(self._dp_id)
        if val is None:
            self._attr_is_on = False
            return
        self._attr_is_on = bool(val)

    def turn_on(self, **kwargs: Any) -> None:
        """打开开关。"""
        self._send_command({self._dp_id: 1})

    def turn_off(self, **kwargs: Any) -> None:
        """关闭开关。"""
        self._send_command({self._dp_id: 0})
