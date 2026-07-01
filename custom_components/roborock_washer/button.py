# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 按钮实体。

实现动作触发型实体：

按钮列表：
    - 启动洗涤按钮（组合发送 DP 200 + 204 + 205 + 设备状态中的可选参数，MQTT 优先）
    - 停止按钮（DP 200 = 0）
    - 暂停按钮（DP 201 = 1）
    - 继续按钮（DP 201 = 0）
    - 关机按钮（DP 202 = 1）

启动命令的参数构建逻辑参考 GUI 的 _build_start_command 方法，
模拟 JS 插件 DPM.startWith 的批量发送行为。
"""

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, CONF_DISABLED_ENTITIES
from .core.device import RoborockDevice
from .entity import RoborockEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """设置按钮平台。

    为每个设备创建预定义的按钮实体。

    Args:
        hass: HomeAssistant 实例
        config_entry: 配置条目
        async_add_entities: 添加实体的回调
    """
    devices = hass.data[DOMAIN]["devices"]
    disabled_entities = set(config_entry.options.get(CONF_DISABLED_ENTITIES, []))
    entities = []

    for device in devices:
        buttons = [
            ("start", StartButton),
            ("stop", StopButton),
            ("pause", PauseButton),
            ("continue", ContinueButton),
            ("shutdown", ShutdownButton),
        ]
        for suffix, cls in buttons:
            uid = f"{device.duid}_{suffix}"
            if uid not in disabled_entities:
                entities.append(cls(device))

    async_add_entities(entities)


class StartButton(RoborockEntity, ButtonEntity):
    """启动洗涤按钮。

    发送组合启动命令（DP 200 + 204 + 205 + 设备状态中的可选参数），
    模拟 JS 插件 DPM.startWith 的批量发送行为。

    启动命令必须包含当前模式和程序，以及设备状态中已有的所有可选参数
    （浸泡、水温、漂洗、转速、烘干模式等）。
    设备固件要求 start 通过 MQTT 发送才能生效，HTTP 作为备选。
    """

    _attr_icon = "mdi:play"

    def __init__(self, device: RoborockDevice):
        """初始化启动按钮。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_start"
        self._attr_name = f"{device.name} 启动"

    async def async_press(self) -> None:
        """按下按钮时发送组合启动命令（MQTT 优先）。

        参考 GUI 的 _send_start_command 方法：
        1. 优先通过 MQTT 发送（与 APP 的 DPM.publishDps 路径一致）
        2. MQTT 不可用或失败时回退到 HTTP API

        命令构建由 client.build_start_command() 完成，
        包含 DP 200 + 204 + 205 + 设备状态中的可选参数。
        """
        client = self.hass.data.get(DOMAIN, {}).get("client")
        if not client:
            _LOGGER.error("客户端不可用，无法发送启动命令")
            return

        await client.async_start_wash(self._device)


class StopButton(RoborockEntity, ButtonEntity):
    """停止按钮。

    发送停止命令（DP 200 = 0）。
    """

    _attr_icon = "mdi:stop"

    def __init__(self, device: RoborockDevice):
        """初始化停止按钮。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_stop"
        self._attr_name = f"{device.name} 停止"

    async def async_press(self) -> None:
        """按下按钮时发送停止命令。"""
        self._send_command({"200": 0})


class PauseButton(RoborockEntity, ButtonEntity):
    """暂停按钮。

    发送暂停命令（DP 201 = 1）。
    """

    _attr_icon = "mdi:pause"

    def __init__(self, device: RoborockDevice):
        """初始化暂停按钮。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_pause"
        self._attr_name = f"{device.name} 暂停"

    async def async_press(self) -> None:
        """按下按钮时发送暂停命令。"""
        self._send_command({"201": 1})


class ContinueButton(RoborockEntity, ButtonEntity):
    """继续按钮。

    发送继续命令（DP 201 = 0），从暂停状态恢复运行。
    """

    _attr_icon = "mdi:play-pause"

    def __init__(self, device: RoborockDevice):
        """初始化继续按钮。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_continue"
        self._attr_name = f"{device.name} 继续"

    async def async_press(self) -> None:
        """按下按钮时发送继续命令。"""
        self._send_command({"201": 0})


class ShutdownButton(RoborockEntity, ButtonEntity):
    """关机按钮。

    发送关机命令（DP 202 = 1）。
    """

    _attr_icon = "mdi:power"

    def __init__(self, device: RoborockDevice):
        """初始化关机按钮。

        Args:
            device: 关联的设备实例
        """
        super().__init__(device)
        self._attr_unique_id = f"{device.duid}_shutdown"
        self._attr_name = f"{device.name} 关机"

    async def async_press(self) -> None:
        """按下按钮时发送关机命令。"""
        self._send_command({"202": 1})
