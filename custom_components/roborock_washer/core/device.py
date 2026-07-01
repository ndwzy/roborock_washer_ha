# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 设备模型。

本模块定义设备数据模型，管理 DP 缓存、属性列表和插件引用。
每个设备实例对应一台石头洗衣机。
"""

import logging
from typing import Any, Optional

_LOGGER = logging.getLogger(__name__)


class RoborockDevice:
    """石头洗衣机设备模型。

    管理设备元数据、DP 状态缓存、属性列表和关联的插件数据。

    Attributes:
        duid: 设备唯一标识符
        name: 设备名称
        product_id: 产品 ID（如 "roborock.wm.a114"）
        local_key: 设备本地密钥（用于 MQTT 解密）
        pv: 协议版本（如 "A01"）
        online: 在线状态
    """

    def __init__(self, client, raw_data: dict, product_schema: dict = None):
        """初始化设备模型。

        Args:
            client: RoborockClient 实例
            raw_data: 设备列表 API 返回的设备原始数据
            product_schema: 产品 Schema 字典
        """
        self._client = client
        self._duid = raw_data.get("duid", "")
        self._name = raw_data.get("name", "Unknown")
        self._product_id = raw_data.get("productId", "")
        self._local_key = raw_data.get("localKey", "")
        self._pv = raw_data.get("pv", "A01")
        self._online = raw_data.get("online", False)
        self._product_schema = product_schema or {}
        self._device_status = {}  # DP 缓存 {dp_id: value}
        self._attributes = []     # 解析后的 DP 属性列表
        self._plugin_data = None  # 关联的插件解析数据
        self._raw_data = raw_data

    @property
    def duid(self) -> str:
        """设备唯一标识符。"""
        return self._duid

    @property
    def name(self) -> str:
        """设备名称。"""
        return self._name

    @property
    def product_id(self) -> str:
        """产品 ID。"""
        return self._product_id

    @property
    def local_key(self) -> str:
        """设备本地密钥（用于 MQTT AES 解密）。"""
        return self._local_key

    @property
    def pv(self) -> str:
        """MQTT 协议版本。"""
        return self._pv

    @property
    def online(self) -> bool:
        """设备在线状态。"""
        return self._online

    @online.setter
    def online(self, value: bool):
        self._online = value

    @property
    def attributes(self) -> list:
        """解析后的 DP 属性列表。"""
        return self._attributes

    @property
    def plugin_data(self):
        """关联的插件解析数据。"""
        return self._plugin_data

    @property
    def product_schema(self) -> dict:
        """产品 Schema（服务端返回的产品元数据）。"""
        return self._product_schema

    @property
    def raw_data(self) -> dict:
        """设备原始数据。"""
        return self._raw_data

    def set_plugin(self, plugin_data):
        """绑定插件并基于插件常量生成属性列表。

        Args:
            plugin_data: PluginData 实例
        """
        self._plugin_data = plugin_data
        from .attribute import build_attributes_from_plugin
        self._attributes = build_attributes_from_plugin(
            plugin_data, self._product_schema
        )

    def update_dp_status(self, dps: dict):
        """从 MQTT 推送更新 DP 状态。

        Args:
            dps: DP 状态字典 {dp_id: value}
        """
        for dp_id, value in dps.items():
            self._device_status[str(dp_id)] = value

    def get_dp_value(self, dp_id: str, default: Any = None) -> Any:
        """获取指定 DP 的当前值。

        Args:
            dp_id: DP ID 字符串，如 "203"
            default: 默认值

        Returns:
            DP 当前值，不存在时返回 default
        """
        return self._device_status.get(str(dp_id), default)

    def get_status_name(self) -> str:
        """获取设备状态的中文名称。

        Returns:
            状态中文名称，未知时返回 "未知"
        """
        from .dp_definitions import DPStatus
        status_val = self.get_dp_value("203")
        if status_val is None:
            return "未知"
        if self._plugin_data:
            name = self._plugin_data.get_status_name(status_val)
            if name:
                return name
        return DPStatus.NAMES.get(status_val, str(status_val))

    def get_error_description(self) -> dict:
        """获取当前错误码的描述。

        Returns:
            {"title": str, "detail": str}，无错误时返回空字典
        """
        error_code = self.get_dp_value("220")
        if not error_code or error_code == 0:
            return {}
        if self._plugin_data:
            return self._plugin_data.get_error_description(error_code)
        from .dp_definitions import FALLBACK_DEVICE_ERRORS
        return FALLBACK_DEVICE_ERRORS.get(error_code, {"title": f"未知错误({error_code})", "detail": ""})
