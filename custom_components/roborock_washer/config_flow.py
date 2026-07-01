# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 配置流程。

实现 HA 配置流程和选项流程：

配置流程：
    第一步 - 用户登录（国家选择、手机号、密码、client_id）
    第二步 - 设备发现与选择（multi_select）

选项流程：
    账号设置 - 修改国家/手机号/密码/client_id
    设备筛选 - 添加/移除设备
    实体筛选 - 选择/取消特定实体
    插件管理 - 切换插件、云端更新检查
"""

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SelectSelectorMode

from .const import (
    DOMAIN,
    NAME,
    CONF_COUNTRY,
    CONF_MOBILE,
    CONF_PASSWORD,
    CONF_CLIENT_ID,
    CONF_SELECTED_DEVICES,
    CONF_VERIFY_SIGNATURE,
    CONF_DISABLED_ENTITIES,
    OPTION_ACCOUNT,
    OPTION_DEVICES,
    OPTION_ENTITIES,
    OPTION_PLUGIN,
)
from .core.client import RoborockClient, RoborockTwoFactorAuthError
from .core.country_config import CountryConfig

_LOGGER = logging.getLogger(__name__)


# 常用国家列表（配置界面展示，完整列表从 API 动态获取）
COMMON_COUNTRIES = [
    ("CN", "中国大陆 (CN)"),
    ("HK", "中国香港 (HK)"),
    ("TW", "中国台湾 (TW)"),
    ("US", "美国 (US)"),
    ("GB", "英国 (GB)"),
    ("DE", "德国 (DE)"),
    ("FR", "法国 (FR)"),
    ("JP", "日本 (JP)"),
    ("KR", "韩国 (KR)"),
    ("RU", "俄罗斯 (RU)"),
    ("AU", "澳大利亚 (AU)"),
    ("SG", "新加坡 (SG)"),
    ("MY", "马来西亚 (MY)"),
    ("TH", "泰国 (TH)"),
    ("VN", "越南 (VN)"),
    ("ID", "印度尼西亚 (ID)"),
    ("IT", "意大利 (IT)"),
    ("ES", "西班牙 (ES)"),
    ("CA", "加拿大 (CA)"),
    ("BR", "巴西 (BR)"),
]


def _get_country_options() -> list:
    """获取国家选项列表。

    优先使用动态获取的国家列表，回退到常用国家列表。

    Returns:
        [(country_code, display_name), ...] 选项列表
    """
    if CountryConfig._country_map:
        options = []
        for code, info in sorted(CountryConfig._country_map.items()):
            name = info.get("name", code)
            options.append((code, f"{name} ({code})"))
        return options
    return COMMON_COUNTRIES


def _build_login_schema(user_input: dict = None) -> vol.Schema:
    """构建登录表单 Schema。

    Args:
        user_input: 用户已输入的数据（用于回填）

    Returns:
        voluptuous Schema
    """
    user_input = user_input or {}
    return vol.Schema({
        vol.Required(CONF_COUNTRY, default=user_input.get(CONF_COUNTRY, "CN")): vol.In(
            {code: name for code, name in _get_country_options()}
        ),
        vol.Required(CONF_MOBILE, default=user_input.get(CONF_MOBILE, "")): str,
        vol.Required(CONF_PASSWORD, default=user_input.get(CONF_PASSWORD, "")): str,
        vol.Required(CONF_CLIENT_ID, description={
            "suggested_value": user_input.get(CONF_CLIENT_ID, "")
        }): str,
    })


class RoborockWasherConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """石头洗衣机配置流程。

    处理用户添加集成的流程：
    1. 输入国家、手机号、密码
    2. 登录验证
    3. 设备发现与选择
    """

    VERSION = 1

    def __init__(self):
        """初始化配置流程。"""
        self._client: RoborockClient = None
        self._login_data: dict = {}
        self._devices: list = []

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> "RoborockWasherOptionsFlow":
        """获取选项流程实例。"""
        return RoborockWasherOptionsFlow(config_entry)

    async def async_step_user(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """第一步：用户登录表单。

        Args:
            user_input: 用户提交的表单数据

        Returns:
            FlowResult
        """
        errors = {}

        if user_input is not None:
            # 验证输入
            country = user_input[CONF_COUNTRY]
            mobile = user_input[CONF_MOBILE]
            password = user_input[CONF_PASSWORD]
            client_id = user_input.get(CONF_CLIENT_ID, "")

            if not mobile or not password or not client_id:
                errors["base"] = "missing_fields"
            else:
                # 关闭上一次尝试遗留的客户端（防止 aiohttp session 泄漏）
                if self._client:
                    await self._client.async_close()
                    self._client = None
                # 尝试登录
                try:
                    self._client = RoborockClient(
                        self.hass, country, mobile, password, client_id
                    )
                    await self._client.async_login()
                    self._login_data = {
                        CONF_COUNTRY: country,
                        CONF_MOBILE: mobile,
                        CONF_PASSWORD: password,
                        CONF_CLIENT_ID: self._client.client_id,
                    }
                    return await self.async_step_devices()
                except RoborockTwoFactorAuthError as e:
                    _LOGGER.error("登录需要二次验证: %s", e)
                    if self._client:
                        await self._client.async_close()
                        self._client = None
                    errors["base"] = "need_2fa"
                except Exception as e:
                    _LOGGER.error("登录失败: %s", e)
                    if self._client:
                        await self._client.async_close()
                        self._client = None
                    errors["base"] = "login_failed"

        return self.async_show_form(
            step_id="user",
            data_schema=_build_login_schema(user_input),
            errors=errors,
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """第二步：设备发现与选择。

        Args:
            user_input: 用户提交的设备选择

        Returns:
            FlowResult
        """
        errors = {}

        if user_input is not None:
            selected = user_input.get(CONF_SELECTED_DEVICES, [])
            if not selected:
                errors["base"] = "no_device_selected"
            else:
                # 创建配置条目前关闭配置流程专用客户端
                # （async_setup_entry 会创建独立的正式客户端）
                if self._client:
                    await self._client.async_close()
                    self._client = None
                title = f"{NAME} ({self._login_data[CONF_MOBILE]})"
                return self.async_create_entry(
                    title=title,
                    data={
                        **self._login_data,
                        CONF_SELECTED_DEVICES: selected,
                    },
                )

        # 发现设备（仅在首次进入或尚未发现时调用）
        if not self._devices:
            try:
                self._devices = await self._client.async_discover_devices()
            except Exception as e:
                _LOGGER.error("设备发现失败: %s", e)
                errors["base"] = "discovery_failed"
                self._devices = []

        # 构建设备选项
        device_options = {}
        default_selected = []
        for dev in self._devices:
            status = "在线" if dev.online else "离线"
            label = f"{dev.name} ({dev.product_id}) - {status}"
            device_options[dev.duid] = label
            if dev.online:
                default_selected.append(dev.duid)

        if not device_options:
            errors["base"] = "no_devices_found"

        schema = vol.Schema({
            vol.Required(
                CONF_SELECTED_DEVICES,
                default=default_selected,
            ): SelectSelector(SelectSelectorConfig(
                options=[{"value": k, "label": v} for k, v in device_options.items()],
                mode=SelectSelectorMode.LIST,
                multiple=True,
            )),
        }) if device_options else vol.Schema({})

        return self.async_show_form(
            step_id="devices",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "device_count": str(len(self._devices)),
            },
        )

    async def async_step_import(self, import_config: dict) -> FlowResult:
        """从 YAML 导入配置（兼容旧版配置方式）。

        Args:
            import_config: YAML 配置字典

        Returns:
            FlowResult
        """
        return await self.async_step_user(import_config)


class RoborockWasherOptionsFlow(config_entries.OptionsFlow):
    """石头洗衣机选项流程。

    提供集成添加后的配置管理：
    - 账号设置（修改国家/手机号/密码/client_id）
    - 设备筛选（添加/移除设备）
    - 实体筛选（选择/取消特定实体）
    - 插件管理（切换插件）
    """

    def __init__(self, config_entry: config_entries.ConfigEntry):
        """初始化选项流程。

        Args:
            config_entry: 当前配置条目
        """
        self._config_entry = config_entry
        self._selected_device_duid = None

    async def _async_save_options_and_reload(self, options: dict) -> FlowResult:
        """显式更新 options 并触发重载，然后结束选项流程。

        HA 的 OptionsFlow async_create_entry 内部会调用 async_update_entry，
        但只有在 options 发生变化时才会调度重载，且重载是异步的。
        在某些场景下（HA 版本差异、options 比较逻辑等），自动重载可能不生效，
        导致用户需要手动点击"重新加载"才能看到变更。

        此方法先显式更新 options，再 await 重载完成，确保变更立即生效。
        最后调用 async_create_entry 结束流程（此时 options 已是最新值，
        不会触发重复重载）。

        Args:
            options: 要保存的完整 options 字典

        Returns:
            FlowResult
        """
        self.hass.config_entries.async_update_entry(
            self._config_entry, options=options
        )
        await self.hass.config_entries.async_reload(
            self._config_entry.entry_id
        )
        return self.async_create_entry(title="", data=options)

    async def async_step_init(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """选项流程入口 - 显示菜单。

        Args:
            user_input: 用户选择

        Returns:
            FlowResult
        """
        return self.async_show_menu(
            step_id="init",
            menu_options={
                OPTION_ACCOUNT: "账号设置",
                OPTION_DEVICES: "设备筛选",
                OPTION_ENTITIES: "实体筛选",
                OPTION_PLUGIN: "插件管理",
            },
        )

    async def async_step_account(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """账号设置 - 修改登录凭据。

        Args:
            user_input: 用户提交的表单数据

        Returns:
            FlowResult
        """
        errors = {}
        current_data = self._config_entry.data

        if user_input is not None:
            country = user_input[CONF_COUNTRY]
            mobile = user_input[CONF_MOBILE]
            password = user_input[CONF_PASSWORD]
            client_id = user_input.get(CONF_CLIENT_ID, "")

            # 验证新凭据
            try:
                test_client = RoborockClient(
                    self.hass, country, mobile, password, client_id
                )
                await test_client.async_login()
                await test_client.async_close()

                # 更新配置
                new_data = {
                    **current_data,
                    CONF_COUNTRY: country,
                    CONF_MOBILE: mobile,
                    CONF_PASSWORD: password,
                    CONF_CLIENT_ID: client_id or test_client.client_id,
                }
                self.hass.config_entries.async_update_entry(
                    self._config_entry, data=new_data
                )
                # 显式触发重载，确保 data 变更立即生效
                return await self._async_save_options_and_reload(
                    dict(self._config_entry.options)
                )
            except RoborockTwoFactorAuthError as e:
                _LOGGER.error("账号更新需要二次验证: %s", e)
                await test_client.async_close()
                errors["base"] = "need_2fa"
            except Exception as e:
                _LOGGER.error("账号更新失败: %s", e)
                await test_client.async_close()
                errors["base"] = "login_failed"

        schema = vol.Schema({
            vol.Required(
                CONF_COUNTRY,
                default=current_data.get(CONF_COUNTRY, "CN"),
            ): vol.In({code: name for code, name in _get_country_options()}),
            vol.Required(
                CONF_MOBILE,
                default=current_data.get(CONF_MOBILE, ""),
            ): str,
            vol.Required(
                CONF_PASSWORD,
                default=current_data.get(CONF_PASSWORD, ""),
            ): str,
            vol.Required(
                CONF_CLIENT_ID,
                description={"suggested_value": current_data.get(CONF_CLIENT_ID, "")},
            ): str,
        })

        return self.async_show_form(
            step_id="account",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """设备筛选 - 添加/移除设备。

        优先使用 hass.data 中已加载的设备列表，避免重复 API 调用。
        已选设备如果不再可用则自动从默认值中移除。

        Args:
            user_input: 用户提交的设备选择

        Returns:
            FlowResult
        """
        errors = {}
        current_data = self._config_entry.data
        current_selected = current_data.get(CONF_SELECTED_DEVICES, [])

        if user_input is not None:
            selected = user_input.get(CONF_SELECTED_DEVICES, [])
            if not selected:
                errors["base"] = "no_device_selected"
            else:
                new_data = {**current_data, CONF_SELECTED_DEVICES: selected}
                self.hass.config_entries.async_update_entry(
                    self._config_entry, data=new_data
                )
                # 设备选择保存后，链转到实体筛选步骤，
                # 让用户可以继续配置实体（也可跳过）。
                return await self.async_step_entities()

        # 优先使用 hass.data 中已加载的设备，避免重复 API 调用
        cached_devices = self.hass.data.get(DOMAIN, {}).get("devices", [])
        if cached_devices:
            devices = cached_devices
        else:
            # 回退到 API 发现
            client: RoborockClient = self.hass.data.get(DOMAIN, {}).get("client")
            devices = []
            if client:
                try:
                    devices = await client.async_discover_devices()
                except Exception as e:
                    _LOGGER.error("设备发现失败: %s", e)
                    errors["base"] = "discovery_failed"

        # 构建设备选项
        device_options = {}
        for dev in devices:
            status = "在线" if dev.online else "离线"
            label = f"{dev.name} ({dev.product_id}) - {status}"
            device_options[dev.duid] = label

        if not device_options:
            errors["base"] = "no_devices_found"
            schema = vol.Schema({})
        else:
            # 过滤掉已不在设备列表中的旧选择，避免 SelectSelector 异常
            valid_defaults = [d for d in current_selected if d in device_options]
            schema = vol.Schema({
                vol.Required(
                    CONF_SELECTED_DEVICES,
                    default=valid_defaults,
                ): SelectSelector(SelectSelectorConfig(
                    options=[{"value": k, "label": v} for k, v in device_options.items()],
                    mode=SelectSelectorMode.LIST,
                    multiple=True,
                )),
            })

        return self.async_show_form(
            step_id="devices",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_entities(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """实体筛选 - 第一步：选择设备。

        先选择一台设备，再进入该设备的实体勾选界面。
        也可选择跳过实体筛选，直接完成配置。

        Args:
            user_input: 用户提交的设备选择

        Returns:
            FlowResult
        """
        if user_input is not None:
            # 用户选择跳过实体筛选
            if user_input.get("skip_entity_select"):
                # 可能从 async_step_devices 链转过来，data 已更新，
                # 需要显式触发重载确保变更生效
                return await self._async_save_options_and_reload(
                    dict(self._config_entry.options)
                )
            # 用户选择了设备，进入实体勾选界面
            device_duid = user_input.get("device_duid")
            if device_duid:
                self._selected_device_duid = device_duid
                return await self.async_step_entity_select()

        # 构建设备选项
        devices = self.hass.data.get(DOMAIN, {}).get("devices", [])
        device_options = {}
        for dev in devices:
            device_options[dev.duid] = f"{dev.name} ({dev.product_id})"

        if not device_options:
            return self.async_abort(reason="no_devices")

        schema = vol.Schema({
            vol.Required("device_duid"): SelectSelector(SelectSelectorConfig(
                options=[{"value": k, "label": v} for k, v in device_options.items()],
                mode=SelectSelectorMode.DROPDOWN,
                multiple=False,
            )),
            vol.Optional("skip_entity_select", default=False): bool,
        })

        return self.async_show_form(
            step_id="entities",
            data_schema=schema,
        )

    async def async_step_entity_select(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """实体筛选 - 第二步：选择启用的实体。

        列出所选设备的所有实体供用户勾选，
        未勾选的实体将被禁用（不创建）。

        Args:
            user_input: 用户提交的实体选择

        Returns:
            FlowResult
        """
        devices_by_duid = self.hass.data.get(DOMAIN, {}).get("devices_by_duid", {})
        selected_duid = getattr(self, "_selected_device_duid", None)
        device = devices_by_duid.get(selected_duid)

        if not device:
            # 设备查找失败 — 记录详细日志并显示错误而非静默回退
            available_duids = list(devices_by_duid.keys()) if devices_by_duid else []
            _LOGGER.warning(
                "实体筛选: 设备查找失败 (selected_duid=%s, available_duids=%s, "
                "hass.data[%s] keys=%s)",
                selected_duid,
                available_duids[:3] if available_duids else "[]",
                DOMAIN,
                list(self.hass.data.get(DOMAIN, {}).keys()),
            )
            return self.async_abort(reason="device_not_found")

        # 构建实体选项列表
        entity_list = self._get_device_entities(device)
        entity_options = {uid: label for uid, label in entity_list}

        # 获取当前已禁用的实体
        disabled = set(self._config_entry.options.get(CONF_DISABLED_ENTITIES, []))
        default_enabled = [
            uid for uid in entity_options if uid not in disabled
        ]

        if user_input is not None:
            selected = set(user_input.get("enabled_entities", []))
            new_disabled = [
                uid for uid in entity_options if uid not in selected
            ]

            # 合并：保留其他设备的禁用实体配置和已有选项，
            # 仅替换当前设备的禁用实体。
            # async_create_entry(data=...) 会整体替换 options，
            # 所以必须将已有选项一并传入。
            current_options = dict(self._config_entry.options)
            current_disabled = set(current_options.get(CONF_DISABLED_ENTITIES, []))
            # 当前设备的所有实体 UID
            device_entity_uids = set(entity_options.keys())
            # 移除当前设备的旧禁用记录，保留其他设备的
            other_devices_disabled = current_disabled - device_entity_uids
            # 合并
            merged_disabled = list(other_devices_disabled | set(new_disabled))
            current_options[CONF_DISABLED_ENTITIES] = merged_disabled

            return await self._async_save_options_and_reload(current_options)

        schema = vol.Schema({
            vol.Required(
                "enabled_entities",
                default=default_enabled,
            ): SelectSelector(SelectSelectorConfig(
                options=[{"value": k, "label": v} for k, v in entity_options.items()],
                mode=SelectSelectorMode.LIST,
                multiple=True,
            )),
        })

        return self.async_show_form(
            step_id="entity_select",
            data_schema=schema,
            description_placeholders={"device_name": device.name},
        )

    def _get_device_entities(self, device) -> list:
        """获取设备的所有实体列表。

        枚举该设备会创建的所有实体（传感器、选择器、开关、数值、按钮），
        用于实体筛选界面展示。

        Args:
            device: RoborockDevice 实例

        Returns:
            [(unique_id, label), ...] 列表
        """
        entities = []
        duid = device.duid

        # 传感器
        entities.append((f"{duid}_status", "传感器：设备状态"))
        entities.append((f"{duid}_time_left", "传感器：剩余时间"))
        entities.append((f"{duid}_error", "传感器：错误码"))
        entities.append((f"{duid}_dryer_start_error", "传感器：洗烘联动错误"))
        entities.append((f"{duid}_door_lock", "传感器：门锁状态"))

        # 选择器
        select_attrs = [
            a for a in device.attributes
            if a.platform == "select" and a.options
        ]
        if not select_attrs:
            from .select import _build_fallback_select_attrs
            select_attrs = _build_fallback_select_attrs()
        for attr in select_attrs:
            entities.append((f"{duid}_{attr.dp_id}", f"选择器：{attr.name}"))

        # 开关
        switch_attrs = [
            a for a in device.attributes
            if a.platform == "switch"
        ]
        if switch_attrs:
            for attr in switch_attrs:
                entities.append((f"{duid}_{attr.dp_id}", f"开关：{attr.name}"))
        else:
            from .switch import _FALLBACK_SWITCH_CONFIGS
            for dp_id, name, icon in _FALLBACK_SWITCH_CONFIGS:
                entities.append((f"{duid}_{dp_id}", f"开关：{name}"))

        # 数值
        entities.append((f"{duid}_preset", "数值：预约时间"))

        # 按钮
        entities.append((f"{duid}_start", "按钮：启动"))
        entities.append((f"{duid}_stop", "按钮：停止"))
        entities.append((f"{duid}_pause", "按钮：暂停"))
        entities.append((f"{duid}_continue", "按钮：继续"))
        entities.append((f"{duid}_shutdown", "按钮：关机"))

        return entities

    async def async_step_plugin(
        self, user_input: dict[str, Any] = None
    ) -> FlowResult:
        """插件管理 - 切换插件、云端更新检查。

        Args:
            user_input: 用户提交的插件选择

        Returns:
            FlowResult
        """
        errors = {}
        current_data = self._config_entry.data
        verify_sig = self._config_entry.options.get(CONF_VERIFY_SIGNATURE, False)

        if user_input is not None:
            # 合并：保留已有选项（如 CONF_DISABLED_ENTITIES），
            # 仅更新 CONF_VERIFY_SIGNATURE。
            current_options = dict(self._config_entry.options)
            current_options[CONF_VERIFY_SIGNATURE] = user_input.get(CONF_VERIFY_SIGNATURE, False)
            return await self._async_save_options_and_reload(current_options)

        schema = vol.Schema({
            vol.Optional(
                CONF_VERIFY_SIGNATURE,
                default=verify_sig,
            ): bool,
        })

        return self.async_show_form(
            step_id="plugin",
            data_schema=schema,
            errors=errors,
        )

