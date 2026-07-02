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

    def _get_current_params_from_entities(self) -> tuple[int | None, int | None, dict]:
        """从 HA 实体状态获取当前所有参数值。

        遍历所有已注册的实体，找到对应设备的选择器，
        返回 mode、program 和可选参数的当前值。

        Returns:
            (mode_value, program_value, optional_params) 元组
            optional_params 是 {dp_id: value} 字典
        """
        mode_val = None
        prog_val = None
        optional_params = {}

        # 可选参数 DP ID 列表（与 GUI 的 _START_OPTIONAL_DPS 完全一致）
        # 只包含启动命令实际需要的参数
        optional_dp_ids = {
            "233",  # Soak 浸泡
            "207",  # Temperature 温度
            "208",  # Rinse 漂洗次数
            "209",  # Spin 转速
            "210",  # DryingMode 烘干模式
            "244",  # DryCareMode 烘干护理
            "211",  # AutoDetergent 自动投放洗涤剂
            "212",  # AutoSoftener 自动投放柔顺剂
        }

        # 遍历所有实体状态，找到该设备的选择器和开关
        # 实体 ID 格式: select.{设备名}_{中文名称} 或 switch.{设备名}_{中文名称}
        device_name_slug = self._device.name.lower().replace(" ", "_")
        select_prefix = f"select.{device_name_slug}_"
        switch_prefix = f"switch.{device_name_slug}_"
        for state in self.hass.states.async_all():
            entity_id = state.entity_id

            # 处理选择器实体
            if entity_id.startswith(select_prefix):
                dp_id = self._get_dp_id_from_entity_id(entity_id, state)
                if dp_id is None:
                    continue
                val = self._get_select_value(state.state, dp_id)

                if dp_id == "204":
                    mode_val = val
                elif dp_id == "205":
                    prog_val = val
                elif dp_id in optional_dp_ids:
                    # val 为 None 时使用 0 作为默认值
                    optional_params[dp_id] = val if val is not None else 0

            # 处理开关实体 (211, 212 自动投放)
            elif entity_id.startswith(switch_prefix):
                dp_id = self._get_dp_id_from_entity_id(entity_id, state)
                if dp_id is None:
                    continue
                # 开关状态转换为 0/1
                if state.state == "on":
                    val = 1
                elif state.state == "off":
                    val = 0
                else:
                    val = None

                if dp_id in optional_dp_ids:
                    # val 为 None 时使用 0 作为默认值
                    optional_params[dp_id] = val if val is not None else 0

        # 如果实体方式没找到，尝试直接从设备状态获取
        if mode_val is None:
            mode_val = self._device.get_dp_value("204")
        if prog_val is None:
            prog_val = self._device.get_dp_value("205")

        return mode_val, prog_val, optional_params

    def _get_dp_id_from_entity_id(self, entity_id: str, state) -> str | None:
        """从 entity_id 和 state 推断 DP ID。

        通过匹配 entity 的 friendly_name 与设备属性的 name 来找到对应的 DP ID。

        Args:
            entity_id: 实体 ID (如 select.h1_air_2_xi_di_mo_shi)
            state: 实体状态对象

        Returns:
            DP ID 字符串，找不到时返回 None
        """
        # 从 state.attributes 获取 friendly_name
        friendly_name = state.attributes.get("friendly_name", "")
        if not friendly_name:
            return None

        # friendly_name 格式: "{设备名} {属性名}" (如 "H1 Air 2 洗涤模式")
        # 移除设备名前缀，得到属性名
        device_prefix = self._device.name + " "
        if friendly_name.startswith(device_prefix):
            attr_name = friendly_name[len(device_prefix):]
        else:
            attr_name = friendly_name

        # 在设备属性中匹配 name
        for attr in self._device.attributes:
            if attr.name == attr_name:
                return attr.dp_id

        _LOGGER.warning("[启动调试] 无法从 friendly_name='%s' 匹配到 DP ID", friendly_name)
        return None

    def _get_select_value(self, state_str: str, dp_id: str) -> int | None:
        """从选择器状态的 label 反查 value。

        Args:
            state_str: 实体状态字符串（选项 label）
            dp_id: DP ID

        Returns:
            对应的数值，找不到时返回 None
        """
        if not state_str or state_str == "unknown" or state_str == "unavailable":
            return None

        # 从设备属性中查找选项映射
        for attr in self._device.attributes:
            if attr.dp_id == dp_id and attr.options:
                for opt in attr.options:
                    if opt.get("label") == state_str:
                        return opt.get("value")

        # 回退到内置枚举
        from .core.dp_definitions import DPMode, DPProgram
        enum_map = {"204": DPMode, "205": DPProgram}
        enum_class = enum_map.get(dp_id)
        if enum_class:
            for val, name in enum_class.NAMES.items():
                if name == state_str:
                    return val

        return None

    async def async_press(self) -> None:
        """按下按钮时发送组合启动命令（MQTT 优先）。

        参考 GUI 的 _send_start_command 方法：
        1. 优先通过 MQTT 发送（与 APP 的 DPM.publishDps 路径一致）
        2. MQTT 不可用或失败时回退到 HTTP API

        命令构建由 client.build_start_command() 完成，
        包含 DP 200 + 204 + 205 + 可选参数。
        所有参数从 HA 实体当前状态读取（与 GUI 一致）。
        """
        client = self.hass.data.get(DOMAIN, {}).get("client")
        if not client:
            _LOGGER.error("客户端不可用，无法发送启动命令")
            return

        # 从 HA 实体状态获取当前所有参数（与 GUI 一致）
        mode, program, optional_params = self._get_current_params_from_entities()

        command = client.build_start_command(
            self._device, mode=mode, program=program, optional_params=optional_params
        )
        await client.async_send_start_command(self._device, command)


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
