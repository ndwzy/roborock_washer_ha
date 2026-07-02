# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - DP 属性解析器。

本模块实现 DP 数据点到 HA 实体属性的映射逻辑。

属性映射有三种来源，按优先级排列：
1. 插件 Bundle + roborock.*.json：最准确，枚举值来自设备固件对应的插件代码
2. 服务端 Schema：从 API 返回的 product schema 中提取 DP 元数据
3. 内置静态定义：dp_definitions.py 中的回退定义
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from .dp_definitions import DP_PLATFORM_MAP

_LOGGER = logging.getLogger(__name__)


@dataclass
class DPAttribute:
    """DP 属性定义。

    描述一个 DP 数据点如何映射到 HA 实体。

    Attributes:
        dp_id: DP ID 字符串，如 "203"
        name: 属性名称（中文），如 "设备状态"
        platform: HA 平台，如 "sensor"、"select"、"switch"、"number"
        icon: MDI 图标名称
        enum_class: 枚举类（用于 Select 实体选项列表），无枚举时为 None
        options: Select 实体的选项列表 [{"value": v, "label": str}]
        min_value: Number 实体最小值
        max_value: Number 实体最大值
        unit: 单位（如 "min"）
        readonly: 是否只读
        device_class: HA 设备类别
    """

    dp_id: str
    name: str
    platform: str
    icon: str = "mdi:washing-machine"
    enum_class: Any = None
    options: list = field(default_factory=list)
    min_value: float = 0
    max_value: float = 100
    unit: str = None
    readonly: bool = False
    device_class: str = None


def build_attributes_from_plugin(plugin_data, product_schema: dict = None) -> list:
    """基于插件常量和 Schema 构建 DP 属性列表。

    优先级：
    1. 插件 Bundle + roborock.*.json 枚举定义
    2. 服务端 Schema
    3. 内置静态定义（DP_PLATFORM_MAP）

    Args:
        plugin_data: PluginData 实例，包含解析后的 DP 枚举常量。
                     为 None 时使用内置静态定义。
        product_schema: 服务端返回的产品 Schema 字典。为 None 时跳过。

    Returns:
        DPAttribute 列表
    """
    attributes = []

    _LOGGER.debug(
        "开始构建属性: plugin_data=%s, dp_mode=%d, dp_programs=%d, enum_map=%d",
        "有" if plugin_data else "无",
        len(plugin_data.dp_mode) if plugin_data else 0,
        len(plugin_data.dp_programs) if plugin_data else 0,
        len(plugin_data.enum_map) if plugin_data else 0,
    )

    for dp_id, config in DP_PLATFORM_MAP.items():
        attr = _build_single_attribute(dp_id, config, plugin_data, product_schema)
        if attr:
            if attr.platform == "select":
                _LOGGER.debug(
                    "DP %s (%s): options=%d, enum_class=%s",
                    dp_id, attr.name, len(attr.options),
                    type(attr.enum_class).__name__ if attr.enum_class else "None",
                )
            attributes.append(attr)

    _LOGGER.info("构建属性完成: %d 个属性", len(attributes))
    return attributes


def _build_single_attribute(dp_id: str, config: dict,
                            plugin_data, product_schema: dict) -> Optional[DPAttribute]:
    """构建单个 DP 属性。

    Args:
        dp_id: DP ID 字符串
        config: DP_PLATFORM_MAP 中的配置字典
        plugin_data: PluginData 实例（可为 None）
        product_schema: 产品 Schema（可为 None）

    Returns:
        DPAttribute 实例，不支持该 DP 时返回 None
    """
    attr = DPAttribute(
        dp_id=dp_id,
        name=config["name"],
        platform=config["platform"],
        icon=config.get("icon", "mdi:washing-machine"),
        enum_class=config.get("enum"),
        unit=config.get("unit"),
    )

    # Number 实体参数
    if attr.platform == "number":
        attr.min_value = config.get("min", 0)
        attr.max_value = config.get("max", 100)

    # 只读判断
    if attr.platform in ("sensor",):
        attr.readonly = True

    # 构建 Select 选项列表
    if attr.platform == "select" and attr.enum_class:
        attr.options = _build_select_options(dp_id, attr.enum_class, plugin_data)

    return attr


def _build_select_options(dp_id: str, enum_class, plugin_data) -> list:
    """构建 Select 实体的选项列表。

    优先使用插件解析的枚举 + roborock.*.json 中文描述，
    回退到内置枚举类的 NAMES 字典。

    Args:
        dp_id: DP ID 字符串
        enum_class: 内置枚举类（如 DPMode）
        plugin_data: PluginData 实例（可为 None）

    Returns:
        选项列表 [{"value": v, "label": str}, ...]
    """
    options = []

    # 尝试从插件数据获取枚举映射
    if plugin_data:
        # 从 enum_map 获取中文描述（roborock.wm.json）
        enum_descs = plugin_data.enum_map.get(int(dp_id), [])

        # 根据 DP ID 选择对应的插件枚举字典
        plugin_enum = _get_plugin_enum_for_dp(dp_id, plugin_data)

        if plugin_enum:
            # 过滤掉值为 None 的条目（Bundle 中引用了枚举名但未找到赋值）
            valid_enum = {k: v for k, v in plugin_enum.items() if v is not None}
            none_count = len(plugin_enum) - len(valid_enum)
            if none_count:
                _LOGGER.debug(
                    "DP %s 枚举有 %d 个条目缺少值定义，已跳过",
                    dp_id, none_count,
                )
            if valid_enum:
                for name, value in sorted(valid_enum.items(), key=lambda x: x[1]):
                    # 优先用 roborock.*.json 的描述
                    desc = next(
                        (o["desc"] for o in enum_descs if o["value"] == value),
                        None,
                    )
                    if not desc and hasattr(enum_class, "NAMES"):
                        desc = enum_class.NAMES.get(value, name)
                    if not desc:
                        desc = name
                    options.append({"value": value, "label": desc})
            else:
                # 插件枚举全部为 None，回退到内置枚举
                _LOGGER.warning(
                    "DP %s 插件枚举全部缺少值定义，回退到内置枚举",
                    dp_id,
                )

    # 回退到内置枚举（仅当插件未提供选项时）
    if not options and hasattr(enum_class, "NAMES"):
        for value, name in sorted(enum_class.NAMES.items()):
            options.append({"value": value, "label": name})

    # DPSpin 特殊处理：使用从 Bundle 提取的 RPM 值作为标签
    if dp_id == "209" and options and plugin_data and plugin_data.dp_spin_display_map:
        for opt in options:
            rpm = plugin_data.dp_spin_display_map.get(opt["value"])
            if rpm is not None:
                opt["label"] = "无脱水" if rpm == 0 else f"{rpm} RPM"

    return options


def _get_plugin_enum_for_dp(dp_id: str, plugin_data):
    """根据 DP ID 获取对应的插件枚举字典。

    将每个 select 类型的 DP ID 映射到插件从 Bundle 中提取的枚举数据。
    Bundle 中的 TypeScript 枚举（如 DPMode、DPProgram 等）包含了
    设备固件实际使用的枚举值，比内置静态定义更准确。

    Args:
        dp_id: DP ID 字符串
        plugin_data: PluginData 实例

    Returns:
        插件枚举字典 {name: value}，无匹配时返回 None
    """
    from .dp_definitions import WasherDP

    enum_map = {
        WasherDP.MODE: plugin_data.dp_mode,
        WasherDP.PROGRAM: plugin_data.dp_programs,
        WasherDP.TEMPERATURE: plugin_data.dp_temperature,
        WasherDP.RINSE: plugin_data.dp_rinse,
        WasherDP.SPIN: plugin_data.dp_spin,
        WasherDP.DRYING_MODE: plugin_data.dp_drying_mode,
        WasherDP.SOAK: plugin_data.dp_soak,
        WasherDP.DRY_CARE_MODE: plugin_data.dp_dry_and_care,
        WasherDP.DRYING_METHOD: plugin_data.dp_dry_method,
        WasherDP.STEAM_VOLUME: plugin_data.dp_steam,
    }

    enum = enum_map.get(dp_id)
    return enum if enum else None
