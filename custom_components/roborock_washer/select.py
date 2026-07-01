# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 选择器实体。

实现可选择的枚举型控制实体：

选择器列表：
    - 洗涤模式选择器（DP 204，选项来自插件 DPMode 枚举）
    - 洗涤程序选择器（DP 205，选项来自插件 DPProgram 枚举）
    - 水温选择器（DP 207，选项来自插件 DPTemperature 枚举）
    - 转速选择器（DP 209，选项来自插件 DPSpin 枚举）
    - 漂洗次数选择器（DP 208，选项来自插件 DPRinse 枚举）
    - 浸泡选择器（DP 233，选项来自插件 DPSoak 枚举）
    - 烘干模式选择器（DP 210，选项来自插件 DPDryingMode 枚举）
"""

import logging
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, CONF_DISABLED_ENTITIES
from .core.attribute import DPAttribute
from .core.device import RoborockDevice
from .core.dp_definitions import (
    WasherDP, DP_PLATFORM_MAP,
    DPMode, DPProgram, DPTemperature, DPRinse, DPSpin,
    DPDryingMode, DPSoak, DPDryAndCare, DPDryMethod, DPSteam,
)
from .entity import RoborockEntity

_LOGGER = logging.getLogger(__name__)


# 回退选择器配置：(dp_id, 名称, 图标, 枚举类)
# 当设备属性中没有 select 类型（插件未加载或解析失败）时使用此列表
_FALLBACK_SELECT_CONFIGS = [
    (WasherDP.MODE, "洗涤模式", "mdi:tune", DPMode),
    (WasherDP.PROGRAM, "洗涤程序", "mdi:format-list-bulleted", DPProgram),
    (WasherDP.TEMPERATURE, "水温", "mdi:thermometer", DPTemperature),
    (WasherDP.RINSE, "漂洗次数", "mdi:water", DPRinse),
    (WasherDP.SPIN, "转速", "mdi:rotate-3d", DPSpin),
    (WasherDP.DRYING_MODE, "烘干模式", "mdi:tumble-dryer", DPDryingMode),
    (WasherDP.SOAK, "浸泡", "mdi:water-opacity", DPSoak),
    (WasherDP.DRY_CARE_MODE, "烘干护理", "mdi:tumble-dryer", DPDryAndCare),
    (WasherDP.DRYING_METHOD, "烘干方法", "mdi:tumble-dryer", DPDryMethod),
    (WasherDP.STEAM_VOLUME, "蒸汽量", "mdi:water-steam", DPSteam),
]


def _build_fallback_select_attrs() -> list:
    """构建回退选择器属性列表。

    使用内置枚举类的 NAMES 字典生成选项列表。

    Returns:
        DPAttribute 列表
    """
    attrs = []
    for dp_id, name, icon, enum_class in _FALLBACK_SELECT_CONFIGS:
        options = [
            {"value": v, "label": n}
            for v, n in sorted(enum_class.NAMES.items())
        ]
        attrs.append(DPAttribute(
            dp_id=dp_id,
            name=name,
            platform="select",
            icon=icon,
            enum_class=enum_class,
            options=options,
        ))
    return attrs


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """设置选择器平台。

    根据设备属性列表中的 select 类型属性创建选择器实体。

    Args:
        hass: HomeAssistant 实例
        config_entry: 配置条目
        async_add_entities: 添加实体的回调
    """
    devices = hass.data[DOMAIN]["devices"]
    disabled_entities = set(config_entry.options.get(CONF_DISABLED_ENTITIES, []))
    entities = []

    for device in devices:
        # 优先从设备属性列表中筛选 select 类型的属性
        select_attrs = [
            attr for attr in device.attributes
            if attr.platform == "select" and attr.options
        ]

        _LOGGER.info(
            "设备 %s select 属性: %d 个（有选项），总计 %d 个属性",
            device.name, len(select_attrs), len(device.attributes),
        )
        # 打印每个 select 属性的详情
        for attr in device.attributes:
            if attr.platform == "select":
                _LOGGER.debug(
                    "  select DP %s (%s): options=%d%s",
                    attr.dp_id, attr.name, len(attr.options),
                    " [跳过-无选项]" if not attr.options else "",
                )

        if select_attrs:
            for attr in select_attrs:
                uid = f"{device.duid}_{attr.dp_id}"
                if uid not in disabled_entities:
                    entities.append(RoborockSelect(device, attr))
        else:
            # 回退到内置配置（插件未加载或解析失败时）
            _LOGGER.warning("设备 %s 无插件选择器属性，使用内置回退", device.name)
            for attr in _build_fallback_select_attrs():
                uid = f"{device.duid}_{attr.dp_id}"
                if uid not in disabled_entities:
                    entities.append(RoborockSelect(device, attr))

    _LOGGER.info("选择器实体创建完成: %d 个", len(entities))
    async_add_entities(entities)


class RoborockSelect(RoborockEntity, SelectEntity):
    """石头洗衣机选择器实体。

    基于 DPAttribute 配置创建选择器，选项列表来自插件枚举。
    """

    def __init__(self, device: RoborockDevice, attr):
        """初始化选择器实体。

        Args:
            device: 关联的设备实例
            attr: DPAttribute 实例，包含 dp_id、name、options 等
        """
        super().__init__(device)
        self._attr = attr
        self._dp_id = attr.dp_id
        self._attr_unique_id = f"{device.duid}_{attr.dp_id}"
        self._attr_name = f"{device.name} {attr.name}"
        self._attr_icon = attr.icon
        self._options = attr.options

    @property
    def options(self) -> list[str]:
        """选择器选项列表。"""
        return [opt["label"] for opt in self._options]

    def _update_state(self):
        """从设备 DP 缓存更新当前选中项。"""
        current_val = self._get_dp_value(self._dp_id)
        if current_val is None:
            self._attr_current_option = None
            return

        # 从选项列表中找到对应值的 label
        for opt in self._options:
            if opt["value"] == current_val:
                self._attr_current_option = opt["label"]
                return

        # 未找到匹配项，显示原始值
        self._attr_current_option = str(current_val)

    def select_option(self, option: str) -> None:
        """用户选择选项时发送控制命令。

        Args:
            option: 用户选择的选项 label
        """
        # 从 label 反查 value
        for opt in self._options:
            if opt["label"] == option:
                self._send_command({self._dp_id: opt["value"]})
                return

        _LOGGER.warning("未找到选项 '%s' 对应的值", option)
