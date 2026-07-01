# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 工具函数。

提供 DP 值格式化、名称映射等辅助功能，
供各平台实体和配置流程使用。
"""

import logging
from typing import Any, Optional

from .core.dp_definitions import DPStatus, DPMode, DPProgram

_LOGGER = logging.getLogger(__name__)


def format_dp_value(dp_id: str, value: Any) -> str:
    """将 DP 值格式化为可读字符串。

    根据 DP ID 选择合适的格式化方式：
    - 状态类 DP 返回中文名称
    - 布尔类 DP 返回 开/关
    - 数值类 DP 返回带单位的字符串
    - 其他返回原始值的字符串形式

    Args:
        dp_id: DP ID 字符串
        value: DP 值

    Returns:
        格式化后的字符串
    """
    if value is None:
        return "未知"

    # 状态枚举
    if dp_id == "203":
        return DPStatus.NAMES.get(value, str(value))

    # 模式枚举
    if dp_id == "204":
        return DPMode.NAMES.get(value, str(value))

    # 程序枚举
    if dp_id == "205":
        return DPProgram.NAMES.get(value, str(value))

    # 布尔类（开关）— 从 DP_PLATFORM_MAP 动态获取，回退到内置集合
    from .core.dp_definitions import DP_PLATFORM_MAP, FALLBACK_SWITCH_DPS
    switch_dps = {
        dp_id for dp_id, cfg in DP_PLATFORM_MAP.items()
        if cfg.get("platform") == "switch"
    }
    if not switch_dps:
        switch_dps = FALLBACK_SWITCH_DPS
    if dp_id in switch_dps:
        return "开" if value else "关"

    # 门锁状态
    if dp_id == "219":
        if value == 1 or value is True:
            return "已锁定"
        return "已解锁"

    # 时间类（分钟）
    if dp_id in ("217", "218", "234"):
        try:
            minutes = int(value)
            if minutes == 0:
                return "0 分钟"
            hours = minutes // 60
            mins = minutes % 60
            if hours > 0 and mins > 0:
                return f"{hours} 小时 {mins} 分钟"
            elif hours > 0:
                return f"{hours} 小时"
            else:
                return f"{mins} 分钟"
        except (ValueError, TypeError):
            return str(value)

    # 错误码
    if dp_id == "220":
        if not value or value == 0:
            return "无错误"
        return f"错误码 {value}"

    return str(value)


def get_dp_name(dp_id: str) -> str:
    """获取 DP ID 对应的中文名称。

    Args:
        dp_id: DP ID 字符串

    Returns:
        中文名称，未知时返回 "DP {dp_id}"
    """
    from .core.dp_definitions import DP_PLATFORM_MAP
    config = DP_PLATFORM_MAP.get(dp_id, {})
    return config.get("name", f"DP {dp_id}")


def get_dp_icon(dp_id: str) -> str:
    """获取 DP ID 对应的 MDI 图标名称。

    Args:
        dp_id: DP ID 字符串

    Returns:
        图标名称字符串
    """
    from .core.dp_definitions import DP_PLATFORM_MAP
    config = DP_PLATFORM_MAP.get(dp_id, {})
    return config.get("icon", "mdi:washing-machine")


def is_readonly_dp(dp_id: str) -> bool:
    """判断 DP 是否为只读（传感器类）。

    Args:
        dp_id: DP ID 字符串

    Returns:
        True 表示只读
    """
    from .core.dp_definitions import DP_PLATFORM_MAP
    config = DP_PLATFORM_MAP.get(dp_id, {})
    return config.get("platform") == "sensor"


def get_platform_for_dp(dp_id: str) -> Optional[str]:
    """获取 DP ID 对应的 HA 平台。

    Args:
        dp_id: DP ID 字符串

    Returns:
        平台名称（sensor/select/switch/number），无映射时返回 None
    """
    from .core.dp_definitions import DP_PLATFORM_MAP
    config = DP_PLATFORM_MAP.get(dp_id, {})
    return config.get("platform")
