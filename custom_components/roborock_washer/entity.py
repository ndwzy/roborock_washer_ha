# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 抽象实体基类。

所有平台实体（Sensor、Select、Switch、Number、Button）均继承此基类，
提供统一的设备关联、事件监听和命令发送能力。

核心功能：
- 关联 RoborockDevice 实例
- 监听 EVENT_DEVICE_DATA_CHANGED 事件，自动更新状态
- 提供 _send_command 方法，通过事件总线发送控制命令
- 统一的设备信息（DeviceInfo）生成
"""

import logging
from typing import Any, Optional

from homeassistant.core import HomeAssistant, Event, callback
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.typing import StateType

from .const import DOMAIN
from .core.device import RoborockDevice
from .core.event import listen_data_changed, fire_control_command

_LOGGER = logging.getLogger(__name__)


class RoborockEntity(Entity):
    """石头洗衣机实体基类。

    所有平台实体的抽象基类，提供设备关联、事件监听和命令发送。

    子类需要实现：
    - _update_state(): 从设备 DP 缓存更新自身状态
    - 可选覆盖 unique_id、name、icon 等属性

    Attributes:
        _device: 关联的 RoborockDevice 实例
        _attr_should_poll: 是否轮询（默认 False，通过事件驱动）
    """

    _attr_should_poll = False

    def __init__(self, device: RoborockDevice):
        """初始化实体基类。

        Args:
            device: 关联的 RoborockDevice 实例
        """
        self._device = device
        self._attr_available = device.online

    @property
    def device_info(self) -> DeviceInfo:
        """设备信息（用于 HA 设备注册表关联）。

        包含设备基本信息和已加载的 Bundle 插件信息（hash、产品 ID、版本号），
        插件信息展示在 hw_version 字段中。
        """
        kwargs = {
            "identifiers": {(DOMAIN, self._device.duid)},
            "name": self._device.name,
            "manufacturer": "Roborock",
            "model": self._device.product_id,
            "sw_version": self._device.pv,
        }

        # 附加 Bundle 插件信息到 hw_version 字段
        plugin = self._device.plugin_data
        if plugin and plugin.hash:
            parts = []
            if plugin.version:
                parts.append(f"v{plugin.version}")
            if plugin.api_level:
                parts.append(f"API {plugin.api_level}")
            if plugin.product_id is not None:
                parts.append(f"PID: {plugin.product_id}")
            elif plugin.product_models:
                # 从 publishConfig 提取第一个可用的产品 ID
                for model_info in plugin.product_models.values():
                    pid = (
                        model_info.get("id_cn")
                        or model_info.get("id_eu")
                        or model_info.get("id_us")
                    )
                    if pid:
                        parts.append(f"PID: {pid}")
                        break
            if plugin.hash:
                parts.append(f"hash: {plugin.hash[:16]}")
            if parts:
                kwargs["hw_version"] = " | ".join(parts)

        return DeviceInfo(**kwargs)

    @property
    def available(self) -> bool:
        """实体是否可用（设备在线时可用）。"""
        return self._device.online

    @property
    def _hass_data(self) -> dict:
        """获取 hass.data 中本集成的数据。"""
        return self.hass.data.get(DOMAIN, {})

    async def async_added_to_hass(self) -> None:
        """实体添加到 HA 时注册事件监听并初始化状态。

        监听 EVENT_DEVICE_DATA_CHANGED 事件，
        当收到对应设备的数据更新时调用 _on_data_changed。

        实体添加后立即从设备 DP 缓存读取初始状态，
        确保 HTTP 首次加载的状态能正确显示。
        """
        self._unsub_data_changed = listen_data_changed(
            self.hass, self._on_data_changed
        )
        # 从 DP 缓存读取初始状态（DP 缓存在 async_discover_devices
        # 中已从 HTTP API 响应的 deviceStatus 字段填充）
        self._update_state()

    async def async_will_remove_from_hass(self) -> None:
        """实体从 HA 移除时取消事件监听。"""
        if hasattr(self, "_unsub_data_changed"):
            self._unsub_data_changed()

    @callback
    def _on_data_changed(self, event: Event) -> None:
        """设备数据变更事件回调。

        当事件中的 duid 与本实体关联的设备匹配时，
        调用 _update_state 更新状态并触发写入。

        Args:
            event: HA 事件对象，data 包含 duid 和 dps
        """
        duid = event.data.get("duid")
        if duid != self._device.duid:
            return

        self._update_state()
        self.async_write_ha_state()

    def _update_state(self):
        """从设备 DP 缓存更新实体状态。

        子类必须实现此方法，从 self._device.get_dp_value() 读取数据
        并更新 self._attr_native_value 或其他状态属性。
        """
        pass

    def _send_command(self, dp_command: dict) -> None:
        """发送设备控制命令。

        通过事件总线发出控制命令，由 __init__.py 中的监听器
        统一通过 HTTP API 发送到设备。

        Args:
            dp_command: DP 命令字典，如 {"200": 1} 启动
        """
        fire_control_command(self.hass, self._device.duid, dp_command)

    def _get_dp_value(self, dp_id: str, default: Any = None) -> Any:
        """获取设备 DP 当前值的便捷方法。

        Args:
            dp_id: DP ID 字符串，如 "203"
            default: 默认值

        Returns:
            DP 当前值
        """
        return self._device.get_dp_value(dp_id, default)
