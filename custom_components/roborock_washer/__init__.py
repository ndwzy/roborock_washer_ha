# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 入口模块。

本模块是 HA 集成的入口，负责：
- 读取配置并创建 IoT 客户端
- 恢复或重新登录会话
- 发现设备并加载插件
- 启动 MQTT 实时监听
- 注册控制命令事件监听
- 转发到各平台（sensor/select/switch/number/button）
- 注册卸载回调

初始化流程::

    async_setup_entry(hass, entry):
      1. 从 entry.data 读取账号配置
      2. 创建 RoborockClient
      3. 尝试从 HA Store 恢复会话，失败则重新登录
      4. 发现设备并加载插件
      5. 为设备绑定插件
      6. 启动 MQTT 监听
      7. 注册控制命令事件监听
      8. 转发到各平台
      9. 注册卸载回调
"""

import asyncio
import logging
from functools import partial

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, Event, callback

from .const import (
    DOMAIN,
    NAME,
    PLATFORMS,
    CONF_COUNTRY,
    CONF_MOBILE,
    CONF_PASSWORD,
    CONF_CLIENT_ID,
    CONF_SELECTED_DEVICES,
    CONF_DISABLED_ENTITIES,
    EVENT_DEVICE_CONTROL,
)
from .core.client import RoborockClient
from .core.device import RoborockDevice
from .core.event import (
    fire_data_changed,
    listen_control_command,
    listen_gateway_status,
    fire_gateway_status,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """YAML 配置方式设置（不支持，仅支持 UI 配置）。

    Args:
        hass: HomeAssistant 实例
        config: YAML 配置字典

    Returns:
        False（不通过 YAML 配置）
    """
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """设置配置条目（UI 配置流程入口）。

    Args:
        hass: HomeAssistant 实例
        entry: 配置条目

    Returns:
        True 表示设置成功

    Raises:
        ConfigEntryNotReady: 设备不可用时抛出，HA 会自动重试
    """
    _LOGGER.info("开始设置 %s 集成", NAME)

    # 读取配置
    country = entry.data.get(CONF_COUNTRY, "CN")
    mobile = entry.data.get(CONF_MOBILE, "")
    password = entry.data.get(CONF_PASSWORD, "")
    client_id = entry.data.get(CONF_CLIENT_ID, "")
    selected_duids = entry.data.get(CONF_SELECTED_DEVICES, [])

    # 创建客户端
    client = RoborockClient(hass, country, mobile, password, client_id)

    # 尝试恢复会话或重新登录
    try:
        restored = await client.async_restore_session()
        if not restored:
            _LOGGER.info("会话缓存无效，执行重新登录")
            await client.async_login()
    except Exception as e:
        _LOGGER.error("登录失败: %s", e)
        await client.async_close()
        from homeassistant.config_entries import ConfigEntryNotReady
        raise ConfigEntryNotReady(f"登录失败: {e}")

    # 发现设备
    try:
        all_devices = await client.async_discover_devices()
    except Exception as e:
        _LOGGER.error("设备发现失败: %s", e)
        await client.async_close()
        from homeassistant.config_entries import ConfigEntryNotReady
        raise ConfigEntryNotReady(f"设备发现失败: {e}")

    # 筛选用户选择的设备
    devices = []
    for dev in all_devices:
        if dev.duid in selected_duids:
            devices.append(dev)

    if not devices:
        _LOGGER.warning("未找到已选择的设备，使用全部发现的设备")
        devices = all_devices

    _LOGGER.info("已选择 %d 台设备", len(devices))
    for dev in devices:
        _LOGGER.info(
            "  设备: name=%s, duid=%s, productId=%s, online=%s",
            dev.name, dev.duid, dev.product_id, dev.online,
        )

    # 加载插件
    try:
        await client.async_load_plugins()
    except Exception as e:
        _LOGGER.warning("插件加载失败，使用内置静态定义: %s", e)

    # 为每个设备绑定插件
    for device in devices:
        await client.async_load_plugin_for_device(device)

    # 存储到 hass.data
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["client"] = client
    hass.data[DOMAIN]["devices"] = devices
    hass.data[DOMAIN]["devices_by_duid"] = {dev.duid: dev for dev in devices}
    hass.data[DOMAIN]["entry_id"] = entry.entry_id

    # 启动 MQTT 监听
    unsub_listeners = []
    mqtt_connected = False
    try:
        mqtt_connected = await client.async_listen_devices(
            devices,
            on_dps_update=partial(_on_dps_update, hass),
            on_log=_on_mqtt_log,
            on_status=partial(_on_mqtt_status, hass),
        )
        if mqtt_connected:
            fire_gateway_status(hass, "online", [dev.duid for dev in devices])
        else:
            _LOGGER.warning("MQTT 连接失败，仅支持 HTTP 控制")
    except Exception as e:
        _LOGGER.error("MQTT 启动失败: %s", e)

    # 注册控制命令事件监听
    async def _on_control_command(event: Event):
        """处理设备控制命令事件。

        实体通过 fire_control_command 发出命令，
        此处监听后发送到设备。

        发送策略（参考 GUI 的普通命令路径）：
        1. 优先 HTTP API 发送
        2. HTTP 失败时尝试 MQTT 备选
        """
        duid = event.data.get("duid")
        command = event.data.get("command")
        if not duid or not command:
            return

        _LOGGER.debug("收到控制命令: %s -> %s", duid, command)

        # HTTP 优先
        try:
            await client.async_send_device_command(duid, command)
            return
        except Exception as http_err:
            _LOGGER.warning("HTTP 发送失败: %s，尝试 MQTT 备选", http_err)

        # MQTT 备选
        if client.mqtt and client.mqtt.connected:
            try:
                mqtt_ok = await client.async_send_device_command_mqtt(duid, command)
                if mqtt_ok:
                    _LOGGER.info("控制命令已通过 MQTT 备选发送: %s", duid)
                else:
                    _LOGGER.error("控制命令发送失败 (HTTP 和 MQTT 均失败): %s", duid)
            except Exception as mqtt_err:
                _LOGGER.error("控制命令发送失败 (HTTP: %s, MQTT: %s)",
                             http_err, mqtt_err)
        else:
            _LOGGER.error("控制命令发送失败 (HTTP: %s), MQTT 不可用", http_err)

    unsub_control = listen_control_command(hass, _on_control_command)
    unsub_listeners.append(unsub_control)

    # 注册网关状态监听 — MQTT 断开/重连时更新设备在线状态
    @callback
    def _on_gateway_status(event: Event):
        """网关/MQTT 连接状态变更回调。

        当 MQTT 连接断开或恢复时，更新所有设备的在线状态，
        并通过 data_changed 事件通知实体刷新 available 属性。
        """
        status = event.data.get("status")
        is_online = status == "online"
        _LOGGER.info("网关状态变更: %s，更新 %d 台设备在线状态", status, len(devices))
        for device in devices:
            device.online = is_online
            # 触发实体刷新（实体会重新读取 available 属性）
            fire_data_changed(hass, device.duid, {})

    unsub_gateway = listen_gateway_status(hass, _on_gateway_status)
    unsub_listeners.append(unsub_gateway)

    # 清理已禁用的实体 — 从实体注册表中移除被禁用的实体，
    # 否则它们会在 UI 中残留为"不可用"状态，直到用户手动删除。
    disabled_entities = set(entry.options.get(CONF_DISABLED_ENTITIES, []))
    if disabled_entities:
        from homeassistant.helpers.entity_registry import (
            async_get as async_get_entity_registry,
        )
        entity_registry = async_get_entity_registry(hass)
        entities_to_remove = []
        for entity_entry in entity_registry.entities.values():
            if (entity_entry.config_entry_id == entry.entry_id
                    and entity_entry.unique_id in disabled_entities):
                entities_to_remove.append(entity_entry.entity_id)
        for entity_id in entities_to_remove:
            entity_registry.async_remove(entity_id)
            _LOGGER.info("已从注册表移除禁用实体: %s", entity_id)

    # 转发到各平台
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # 触发初始状态刷新 — 实体已在 async_added_to_hass 中从 DP 缓存读取初始状态，
    # 此处额外触发 data_changed 事件作为安全保障，确保所有实体都能正确显示
    # HTTP 首次加载的设备状态。
    for device in devices:
        fire_data_changed(hass, device.duid, {})

    # 注册卸载回调 — 仅取消事件监听，其余清理由顶层 async_unload_entry 完成
    async def _async_unload_entry() -> None:
        """卸载时取消事件监听，防止事件监听泄漏。"""
        _LOGGER.info("取消 %s 集成的事件监听", NAME)
        for unsub in unsub_listeners:
            unsub()

    entry.async_on_unload(_async_unload_entry)

    _LOGGER.info("%s 集成设置完成 (设备=%d, MQTT=%s)",
                 NAME, len(devices), "已连接" if mqtt_connected else "未连接")
    return True


async def _on_dps_update(hass: HomeAssistant, duid: str, dps: dict):
    """MQTT DPS 更新回调。

    当 MQTT 收到设备状态推送时调用此函数，
    通过事件总线通知各实体更新状态。

    Args:
        hass: HomeAssistant 实例
        duid: 设备唯一标识符
        dps: DP 状态字典
    """
    # 更新设备 DP 缓存
    devices_by_duid = hass.data.get(DOMAIN, {}).get("devices_by_duid", {})
    device = devices_by_duid.get(duid)
    if device:
        device.update_dp_status(dps)

    # 通过事件总线通知实体
    fire_data_changed(hass, duid, dps)


async def _on_mqtt_log(msg: str):
    """MQTT 日志回调。

    Args:
        msg: 日志消息
    """
    _LOGGER.debug("MQTT: %s", msg)


async def _on_mqtt_status(hass: HomeAssistant, status: str, duids: list):
    """MQTT 连接状态变更回调。

    当 MQTT 连接断开或恢复时调用，通过事件总线通知各模块。
    重连后主动刷新设备状态以恢复实时数据。

    Args:
        hass: HomeAssistant 实例
        status: "online" 或 "offline"
        duids: 受影响的设备 DUID 列表
    """
    _LOGGER.info("MQTT 连接状态变更: %s (设备: %d)", status, len(duids))
    fire_gateway_status(hass, status, duids)

    # MQTT 重连后主动刷新设备状态（恢复实时数据）
    if status == "online" and duids:
        _LOGGER.info("MQTT 重连，主动刷新设备状态...")
        client = hass.data.get(DOMAIN, {}).get("client")
        if client:
            try:
                home_data = await client.async_get_home_devices()
                devices_data = home_data.get("devices", [])
                devices_by_duid = hass.data.get(DOMAIN, {}).get("devices_by_duid", {})
                for dev_data in devices_data:
                    duid = dev_data.get("duid")
                    if duid in devices_by_duid:
                        device = devices_by_duid[duid]
                        device_status = dev_data.get("deviceStatus", {})
                        if device_status:
                            device.update_dp_status(device_status)
                            fire_data_changed(hass, duid, device_status)
                _LOGGER.info("设备状态刷新完成")
            except Exception as e:
                _LOGGER.warning("MQTT 重连后状态刷新失败: %s", e)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """卸载配置条目。

    HA 框架调用此函数卸载集成。负责：
    1. 卸载各平台实体（触发 entry.async_on_unload 回调取消事件监听）
    2. 停止 MQTT 连接
    3. 关闭 HTTP 会话
    4. 清理 hass.data

    Args:
        hass: HomeAssistant 实例
        entry: 配置条目

    Returns:
        True 表示卸载成功
    """
    _LOGGER.info("开始卸载 %s 集成", NAME)

    # 卸载平台（同时触发 async_on_unload 回调，取消事件监听）
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        client: RoborockClient = hass.data.get(DOMAIN, {}).get("client")
        if client:
            await client.async_stop_mqtt()
            await client.async_close()
        hass.data.pop(DOMAIN, None)

    return unload_ok
