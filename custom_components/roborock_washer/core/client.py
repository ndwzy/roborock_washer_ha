# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - IoT 客户端模块。

本模块整合 HTTP API 调用、MQTT 客户端管理和插件加载，
是整个集成的核心协调器。

核心功能：
- 异步登录流程：国家选择→域名确定→密钥协商→密码加密→登录→提取 rriot
- 设备发现：getHomeDetail → get_home_devices → 获取设备列表与产品 Schema
- HTTP 控制命令：Hawk 签名 → POST /devices/{duid}/command
- 会话管理：HA Store 缓存、Token 过期自动重登录、401 自动重试
- MQTT 监听：启动 MQTT 客户端订阅设备状态推送
- 插件加载：为设备匹配插件并解析 DP 常量

关键改造（相比原始 roborock_crypto.py）：
- requests 同步调用 → aiohttp 异步调用
- Hawk 签名计算直接在事件循环中执行（CPU 密集但很快）
- AES 加解密通过 hass.async_add_executor_job 调度
- 会话缓存从 JSON 文件改为 HA Store
- 登录域名四区域可选（cniot/euiot/usiot/ruiot）
- 请求头语言和区号随国家选择动态变化
"""

import json
import logging
import time
from typing import Optional

import aiohttp

from .crypto import RoborockCrypto, RoborockHawk, RoborockSession
from .country_config import CountryConfig
from .mqtt_client import RoborockMQTTClient
from .plugin_loader import PluginLoader, PluginData
from .device import RoborockDevice
from ..const import (
    APP_VERSION,
    PHONE_MODEL,
    PHONE_SYSTEM,
    USER_AGENT,
    IOT_SDK_VERSION,
    APP_NAME,
    USER_AGREEMENT_VERSION,
    PRIVACY_POLICY_VERSION,
)

_LOGGER = logging.getLogger(__name__)


class RoborockTwoFactorAuthError(Exception):
    """服务器要求二次验证时抛出的异常。"""

    pass


class RoborockClient:
    """石头科技 IoT 统一客户端（HA 异步环境）。

    整合登录、缓存、IoT 操作、MQTT 管理和插件加载，
    提供自动 Token 刷新能力。

    用法::

        client = RoborockClient(hass, country="CN", mobile="180xxxx",
                                password="xxxx", client_id="...")
        await client.async_login()
        devices = await client.async_get_home_devices()
        await client.async_listen_devices(devices, on_dps_update=callback)
        await client.async_send_device_command(duid, {"200": 1})
    """

    def __init__(self, hass, country: str, mobile: str, password: str,
                 client_id: str = ""):
        """初始化客户端。

        Args:
            hass: HomeAssistant 实例
            country: 国家 ISO 编码，如 "CN"、"DE"
            mobile: 手机号
            password: 密码明文
            client_id: 客户端标识（用户从 App 抓包获取）
        """
        self._hass = hass
        self._country = country
        self._mobile = mobile
        self._password = password
        self._client_id = client_id

        # 加密与认证组件
        self._crypto = RoborockCrypto()
        self._hawk = RoborockHawk()
        self._session_mgr = RoborockSession(hass)

        # 登录状态
        self._token: Optional[str] = None
        self._rruid: Optional[str] = None
        self._rriot: Optional[dict] = None
        self._login_time: float = 0

        # 域名
        self._login_host = CountryConfig.get_login_host(country)
        self._iot_host = "https://api-cn.roborock.com"

        # MQTT 客户端
        self._mqtt: Optional[RoborockMQTTClient] = None
        self._mqtt_devices: list = []       # 供认证失败重连使用
        self._mqtt_callbacks: dict = {}     # 供认证失败重连使用

        # 插件加载器
        self._plugin_loader = PluginLoader(hass)

        # 重试标记（防止 401 无限循环）
        self._retrying = False

        # aiohttp 会话
        self._http_session: Optional[aiohttp.ClientSession] = None

    # ==================== 属性 ====================

    @property
    def client_id(self) -> str:
        """客户端标识。"""
        return self._client_id

    @property
    def token(self) -> Optional[str]:
        """当前登录 Token。"""
        return self._token

    @property
    def rruid(self) -> Optional[str]:
        """用户 ID。"""
        return self._rruid

    @property
    def rriot(self) -> Optional[dict]:
        """rriot 对象（包含 MQTT/API 域名等信息）。"""
        return self._rriot

    @property
    def country(self) -> str:
        """国家 ISO 编码。"""
        return self._country

    @property
    def login_host(self) -> str:
        """登录域名。"""
        return self._login_host

    @property
    def iot_host(self) -> str:
        """IoT API 域名。"""
        return self._iot_host

    @property
    def hawk(self) -> RoborockHawk:
        """Hawk 认证实例。"""
        return self._hawk

    @property
    def crypto(self) -> RoborockCrypto:
        """加密工具实例。"""
        return self._crypto

    @property
    def plugin_loader(self) -> PluginLoader:
        """插件加载器。"""
        return self._plugin_loader

    @property
    def mqtt(self) -> Optional[RoborockMQTTClient]:
        """MQTT 客户端实例。"""
        return self._mqtt

    @property
    def is_logged_in(self) -> bool:
        """是否已登录且 Token 存在。

        不做 TTL 检查——仅判断 token 和 rriot 是否存在。
        真正的过期判断由服务端 401 响应触发被动重登录。
        """
        return (
            self._token is not None
            and self._rriot is not None
            and self._session_mgr.is_token_valid({
                "token": self._token,
            })
        )

    # ==================== HTTP 会话管理 ====================

    async def _get_http_session(self) -> aiohttp.ClientSession:
        """获取或创建 aiohttp ClientSession。

        Returns:
            aiohttp ClientSession 实例
        """
        if self._http_session is None or self._http_session.closed:
            self._http_session = aiohttp.ClientSession(
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=30),
            )
        return self._http_session

    async def async_close(self):
        """关闭客户端，释放资源。"""
        if self._mqtt:
            await self._mqtt.async_disconnect()
            self._mqtt = None
        if self._http_session and not self._http_session.closed:
            await self._http_session.close()
        self._http_session = None

    # ==================== 请求头构造 ====================

    def _build_account_headers(self) -> dict:
        """构造账号层通用请求头。

        用于登录、获取家庭详情等账号层 API。
        请求头根据国家动态确定语言和区号。

        Returns:
            请求头字典
        """
        headers = {
            "Accept": "*/*",
            "header_clientlang": CountryConfig.get_locale(self._country),
            "header_appversion": APP_VERSION,
            "Accept-Language": f"{CountryConfig.get_locale(self._country)},"
                               f"{CountryConfig.get_locale(self._country).split('-')[0]};q=0.9,en;q=0.8",
            "header_phonesystem": PHONE_SYSTEM,
            "Accept-Encoding": "gzip, deflate, br",
            "User-Agent": USER_AGENT,
            "Connection": "keep-alive",
            "header_clientid": self._client_id,
            "header_phonemodel": PHONE_MODEL,
            "header_countrycode": CountryConfig.get_phone_code(self._country),
        }
        if self._rruid:
            headers["header_username"] = self._rruid
        if self._token:
            headers["Authorization"] = self._token
        return headers

    def _build_iot_headers(self, hawk_header: str) -> dict:
        """构造 IoT 层请求头。

        用于设备控制、设备列表等 IoT 层 API（需 Hawk 认证）。

        Args:
            hawk_header: Hawk Authorization 头字符串

        Returns:
            请求头字典
        """
        return {
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "X-IOTSDK-VERSION": IOT_SDK_VERSION,
            "X-UID": self._hawk.iot_uuid or "",
            "X-APP-NAME": APP_NAME,
            "Accept": "*/*",
            "User-Agent": USER_AGENT,
            "Authorization": hawk_header,
            "Accept-Language": f"{CountryConfig.get_locale(self._country)},"
                               f"{CountryConfig.get_locale(self._country).split('-')[0]};q=0.9,en;q=0.8",
            "X-APP-VERSION-CODE": APP_VERSION,
        }

    # ==================== 登录流程 ====================

    async def async_login(self) -> dict:
        """执行完整异步登录流程。

        流程：确定国家→获取登录域名→密钥协商→密码 AES 加密→登录请求→提取 token 和 rriot→保存会话

        Returns:
            登录响应数据字典

        Raises:
            Exception: 登录失败时抛出异常
        """
        _LOGGER.info("开始登录流程: country=%s, mobile=%s", self._country, self._mobile)

        # 获取登录域名
        self._login_host = CountryConfig.get_login_host(self._country)

        # 获取国家区号
        country_code = CountryConfig.get_phone_code(self._country)

        session = await self._get_http_session()

        # 尝试从缓存恢复会话
        cache = await self._session_mgr.async_load()
        if cache and self._session_mgr.is_token_valid(cache):
            _LOGGER.info("从缓存恢复会话")
            self._restore_from_cache(cache)
            if self.is_logged_in:
                return cache

        # 密钥协商——缓存中无密钥时才协商，有密钥直接复用
        # （不做 TTL 过期检查，与 APP 行为一致，一直用到 401 再重新登录时协商）
        if not self._session_mgr.is_key_valid(cache):
            _LOGGER.info("密钥不存在，执行密钥协商")
            await self._crypto.async_negotiate_key(session, self._login_host)
        else:
            _LOGGER.info("使用缓存的密钥，跳过协商")
            self._crypto.set_keys(
                cache.get("secret_key"),
                cache.get("serial_key_s"),
                cache.get("key_updated_ts", 0),
            )

        # 密码加密（在 executor 中执行 AES 加密）
        encrypted_password = await self._hass.async_add_executor_job(
            self._crypto.encrypt_password, self._password
        )

        # 构造请求头
        headers = self._build_account_headers()
        headers.update(self._crypto.build_mercy_header())
        headers["Content-Type"] = "application/x-www-form-urlencoded"

        # 登录请求（V5 接口）
        url = f"{self._login_host}/api/v5/auth/mobile/login/pwd"
        body = {
            "countryCode": country_code,
            "mobile": self._mobile,
            "password": encrypted_password,
            "userAgreementVersion": USER_AGREEMENT_VERSION,
            "privacyPolicyVersion": PRIVACY_POLICY_VERSION,
        }

        _LOGGER.debug("登录请求 URL: %s", url)
        _LOGGER.debug("登录请求头: %s", {k: v for k, v in headers.items() if k != "password"})
        _LOGGER.debug("登录请求体(不含密码): countryCode=%s, mobile=%s, userAgreementVersion=%s, privacyPolicyVersion=%s",
                      body.get("countryCode"), body.get("mobile"),
                      body.get("userAgreementVersion"), body.get("privacyPolicyVersion"))

        async with session.post(url, headers=headers, data=body) as resp:
            result = await resp.json()

        _LOGGER.debug("V5 登录响应: code=%s, msg=%s, 完整响应=%s",
                      result.get("code"), result.get("msg"), result)

        if result.get("code") != 200:
            # 检测是否为二次验证错误
            msg = result.get("msg", "")
            if "二次验证" in msg or "two step" in msg.lower() or "twostep" in msg.lower():
                _LOGGER.warning("V5 登录需要二次验证，尝试 V3 接口 (twoStep=0)")
                result = await self._login_v3_fallback(
                    session, headers, country_code, encrypted_password
                )

            if result.get("code") != 200:
                _LOGGER.error(
                    "登录失败: code=%s, msg=%s, 完整响应=%s",
                    result.get("code"),
                    result.get("msg", "未知错误"),
                    result,
                )
                msg = result.get("msg", "未知错误")
                if "二次验证" in msg or "two step" in msg.lower() or "twostep" in msg.lower():
                    raise RoborockTwoFactorAuthError(
                        "服务器要求二次验证。请通过抓包（如 Stream/Charles/mitmproxy）"
                        "从石头科技 App 的登录请求头中提取 header_clientid 字段，"
                        "在配置页面的「客户端 ID」中填入该值后重试。"
                    )
                raise Exception(f"登录失败: {msg}")

        # 提取登录信息
        data = result.get("data", {})
        self._token = data.get("token")
        self._rruid = data.get("rruid")
        self._rriot = data.get("rriot")
        self._login_time = time.time()

        # 设置 Hawk 凭证
        if self._rriot:
            self._hawk.set_credentials_from_rriot(self._rriot)
            api_host = self._rriot.get("r", {}).get("a", "https://api-cn.roborock.com")
            self._hawk.set_iot_host(api_host)
            self._iot_host = api_host

        # 保存会话缓存
        await self._async_save_session()

        _LOGGER.info("登录成功: rruid=%s, iot_host=%s", self._rruid, self._iot_host)
        return data

    async def _login_v3_fallback(self, session: aiohttp.ClientSession,
                                   headers: dict, country_code: str,
                                   encrypted_password: str) -> dict:
        """V3 登录接口回退（带 twoStep=0 跳过二次验证）。

        当 V5 接口返回"需要二次验证"时，尝试使用 V3 接口并显式设置 twoStep=0。

        Args:
            session: aiohttp 会话
            headers: 请求头（已含 Mercy Header）
            country_code: 国家区号
            encrypted_password: 加密后的密码

        Returns:
            登录响应 JSON 字典
        """
        url = f"{self._login_host}/api/v3/auth/mobile/login"
        body = {
            "countryCode": country_code,
            "mobile": self._mobile,
            "password": encrypted_password,
            "version": USER_AGREEMENT_VERSION,
            "twoStep": 0,
        }

        _LOGGER.info("尝试 V3 登录接口: %s", url)

        async with session.post(url, headers=headers, data=body) as resp:
            result = await resp.json()

        _LOGGER.debug(
            "V3 登录响应: code=%s, msg=%s", result.get("code"), result.get("msg")
        )
        return result

    async def async_restore_session(self) -> bool:
        """尝试从 HA Store 恢复会话。

        Returns:
            True 表示恢复成功且 Token 有效
        """
        cache = await self._session_mgr.async_load()
        if not cache or not self._session_mgr.is_token_valid(cache):
            return False

        self._restore_from_cache(cache)
        _LOGGER.info("会话恢复成功: rruid=%s", self._rruid)
        return True

    def _restore_from_cache(self, cache: dict):
        """从缓存字典恢复会话状态。

        Args:
            cache: 缓存字典
        """
        self._token = cache.get("token")
        self._rruid = cache.get("rruid")
        self._rriot = cache.get("rriot")
        self._login_time = cache.get("login_time", 0)
        self._country = cache.get("country", self._country)
        self._login_host = CountryConfig.get_login_host(self._country)

        # 恢复密钥
        secret_key = cache.get("secret_key")
        serial_key_s = cache.get("serial_key_s")
        if secret_key and serial_key_s:
            self._crypto.set_keys(secret_key, serial_key_s,
                                  cache.get("key_updated_ts", 0))

        # 恢复 Hawk 凭证
        if self._rriot:
            self._hawk.set_credentials_from_rriot(self._rriot)
            api_host = self._rriot.get("r", {}).get("a", "https://api-cn.roborock.com")
            self._hawk.set_iot_host(api_host)
            self._iot_host = api_host

            # 恢复时间偏移
            time_delta = cache.get("time_delta", 0)
            self._hawk.set_credentials(
                self._hawk.iot_hash,
                self._hawk.iot_uuid,
                self._hawk.iot_session,
                time_delta,
            )

    async def _async_save_session(self):
        """保存当前会话到 HA Store。"""
        # 加密密码（在 executor 中执行）
        encrypted_password = None
        if self._password:
            try:
                encrypted_password = await self._hass.async_add_executor_job(
                    self._crypto.encrypt_password, self._password
                )
            except Exception:
                pass

        cache = {
            "login_time": self._login_time,
            "country": self._country,
            "country_code": CountryConfig.get_phone_code(self._country),
            "mobile": self._mobile,
            "password_enc": encrypted_password,
            "token": self._token,
            "rruid": self._rruid,
            "rriot": self._rriot,
            "secret_key": self._crypto.secret_key,
            "serial_key_s": self._crypto.serial_key_s,
            "key_updated_ts": self._crypto.last_updated_ts,
            "time_delta": self._hawk.time_delta,
            "client_id": self._client_id,
        }
        await self._session_mgr.async_save(cache)

    async def async_refresh_session(self) -> bool:
        """会话刷新（Token 过期时重新登录）。

        清除缓存后重新执行登录流程。

        Returns:
            True 表示刷新成功
        """
        if self._retrying:
            return False

        _LOGGER.info("会话刷新: 重新登录")
        self._retrying = True
        try:
            await self._session_mgr.async_clear()
            await self.async_login()
            return True
        except Exception as e:
            _LOGGER.error("会话刷新失败: %s", e)
            return False
        finally:
            self._retrying = False

    # ==================== HTTP API 调用 ====================

    async def _async_do_request(self, method: str, url: str,
                                 headers: dict, data=None,
                                 use_hawk: bool = False,
                                 hawk_body: str = None,
                                 _is_retry: bool = False) -> dict:
        """统一异步请求方法，处理时间偏移更新和 401 重试。

        Args:
            method: HTTP 方法（GET/POST）
            url: 请求 URL
            headers: 请求头字典
            data: 表单数据
            use_hawk: 是否使用 Hawk 认证
            hawk_body: Hawk 签名用的 body 字符串
            _is_retry: 内部参数，标记是否为 401 重试请求（防止无限循环）

        Returns:
            响应 JSON 字典

        Raises:
            Exception: 请求失败时抛出异常
        """
        session = await self._get_http_session()

        kwargs = {"headers": headers}
        if data is not None:
            kwargs["data"] = data

        _LOGGER.debug("发送请求: %s %s (use_hawk=%s, retry=%s)",
                       method, url, use_hawk, _is_retry)

        async with session.request(method, url, **kwargs) as resp:
            # 更新时间偏移
            server_ts_str = resp.headers.get("x-timestamp")
            if server_ts_str:
                try:
                    self._hawk.update_time_delta(float(server_ts_str))
                except (ValueError, TypeError):
                    pass

            # 读取响应体（只读取一次）
            resp_text = await resp.text()

            _LOGGER.debug("响应: status=%s, url=%s, body=%s",
                          resp.status, url, resp_text[:500])

            # 处理 401
            if resp.status == 401 and not _is_retry:
                _LOGGER.info("收到 401 (url=%s)，尝试刷新会话", url)
                if await self.async_refresh_session():
                    # 重新生成请求头并重试
                    if use_hawk:
                        new_hawk = self._hawk.generate_hawk_header(url, method, hawk_body)
                        headers["Authorization"] = new_hawk
                    else:
                        headers = self._build_account_headers()
                    return await self._async_do_request(
                        method, url, headers, data, use_hawk, hawk_body,
                        _is_retry=True,
                    )
                else:
                    _LOGGER.error("会话刷新失败，无法重试 401 请求: %s", url)

            # 非 200 HTTP 状态码警告
            if resp.status != 200:
                _LOGGER.info(
                    "HTTP 状态码异常: %s %s -> %d, body=%s",
                    method, url, resp.status, resp_text[:500],
                )

            # 解析 JSON
            try:
                result = json.loads(resp_text)
            except (json.JSONDecodeError, ValueError) as e:
                _LOGGER.error(
                    "JSON 解析失败: %s, url=%s, status=%d, body=%s",
                    e, url, resp.status, resp_text[:500],
                )
                raise Exception(
                    f"请求失败 (HTTP {resp.status}): 响应非 JSON 格式"
                )

        return result

    async def async_get_home_detail(self) -> dict:
        """获取家庭详情（账号层 API）。

        GET /api/v1/getHomeDetail

        Returns:
            家庭信息 JSON，包含 rrHomeId
        """
        url = f"{self._login_host}/api/v1/getHomeDetail"
        headers = self._build_account_headers()
        result = await self._async_do_request("GET", url, headers)
        _LOGGER.debug(
            "getHomeDetail 响应: code=%s, msg=%s",
            result.get("code") if isinstance(result, dict) else "N/A",
            result.get("msg") if isinstance(result, dict) else "N/A",
        )
        return result

    async def async_get_home_devices(self) -> dict:
        """获取家庭设备列表与产品 Schema（IoT 层 API）。

        先调用 getHomeDetail 获取 rrHomeId，
        再调用 GET /v4/user/homes/{rrHomeId} 获取设备列表。

        Returns:
            包含设备列表、产品 Schema、设备实时状态的字典

        Raises:
            Exception: 获取失败时抛出异常
        """
        # 第一步：获取家庭详情
        home_detail = await self.async_get_home_detail()
        if not isinstance(home_detail, dict) or home_detail.get("code") != 200:
            _LOGGER.error(
                "getHomeDetail 失败，完整响应: %s",
                home_detail if isinstance(home_detail, dict) else str(home_detail),
            )
            raise Exception(
                f"获取家庭详情失败: code={home_detail.get('code') if isinstance(home_detail, dict) else 'N/A'}, "
                f"msg={home_detail.get('msg') if isinstance(home_detail, dict) else 'N/A'}"
            )

        rr_home_id = home_detail.get("data", {}).get("rrHomeId")
        if not rr_home_id:
            _LOGGER.error("家庭详情中未找到 rrHomeId，完整响应: %s", home_detail)
            raise Exception("家庭详情中未找到 rrHomeId")

        _LOGGER.info("获取到家庭 ID: %s", rr_home_id)

        # 第二步：获取设备列表
        url = f"{self._iot_host}/v4/user/homes/{rr_home_id}"
        hawk_header = self._hawk.generate_hawk_header(url, "GET")
        headers = self._build_iot_headers(hawk_header)

        _LOGGER.debug(
            "获取设备列表: url=%s, iot_host=%s, hawk_uuid=%s",
            url, self._iot_host, self._hawk.iot_uuid,
        )

        result = await self._async_do_request("GET", url, headers, use_hawk=True)

        # IoT 层 API 响应格式与账号层不同：
        #   账号层: {"code": 200, "data": {...}, "msg": "..."}
        #   IoT层: {"status": "ok", "success": true, "result": {...}}
        if not isinstance(result, dict):
            raise Exception(f"获取设备列表失败: 返回类型异常 {type(result)}")

        is_ok = (
            result.get("code") == 200
            or result.get("status") == "ok"
            or result.get("success") is True
        )
        if not is_ok:
            _LOGGER.error(
                "获取设备列表失败，完整响应: %s, url=%s",
                json.dumps(result, ensure_ascii=False),
                url,
            )
            raise Exception(
                f"获取设备列表失败: code={result.get('code')}, "
                f"status={result.get('status')}, success={result.get('success')}, "
                f"msg={result.get('msg')}"
            )

        # 兼容两种数据字段: result (IoT层) / data (账号层)
        return result.get("result", result.get("data", {}))

    async def async_send_device_command(self, duid: str,
                                         command_dict: dict) -> dict:
        """发送设备控制命令（HTTP API）。

        POST /devices/{duid}/command
        使用 Hawk 认证签名，body 格式为 command={json}。

        Args:
            duid: 设备唯一标识符
            command_dict: DP 控制命令字典，如 {"200": 1} 启动

        Returns:
            命令响应 JSON

        Raises:
            Exception: 发送失败时抛出异常
        """
        url = f"{self._iot_host}/devices/{duid}/command"
        # 使用紧凑 JSON 格式，确保 Hawk 签名的 body 与实际发送的 body 一致
        command_json = json.dumps(command_dict, separators=(",", ":"))
        body_str = f"command={command_json}"

        hawk_header = self._hawk.generate_hawk_header(url, "POST", body_str)
        headers = self._build_iot_headers(hawk_header)
        headers["Content-Type"] = "application/x-www-form-urlencoded"

        _LOGGER.debug("发送控制命令: %s -> %s", duid, command_json)

        result = await self._async_do_request(
            "POST", url, headers, data=body_str,
            use_hawk=True, hawk_body=body_str
        )

        # IoT 层 API 响应格式: {"status": "ok", "success": true, ...}
        # 兼容账号层格式: {"code": 200, "msg": "..."}
        if isinstance(result, dict):
            is_ok = (
                result.get("code") == 200
                or result.get("status") == "ok"
                or result.get("success") is True
            )
            if not is_ok:
                _LOGGER.error(
                    "控制命令发送失败: code=%s, status=%s, msg=%s",
                    result.get("code"), result.get("status"), result.get("msg"),
                )
                raise Exception(
                    f"控制命令发送失败: code={result.get('code')}, "
                    f"status={result.get('status')}, msg={result.get('msg')}"
                )

        return result

    async def async_send_device_command_mqtt(self, duid: str,
                                              command_dict: dict,
                                              pv: str = None) -> bool:
        """通过 MQTT 发送设备控制命令（低延迟通道）。

        构建加密二进制帧并发布到 MQTT Topic。
        PV 版本优先级：MQTT 自动检测 > 传入参数 > 默认 A01。

        Args:
            duid: 设备唯一标识符
            command_dict: DP 控制命令字典
            pv: 设备协议版本（如 "A01"/"B01"），作为自动检测的回退

        Returns:
            True 表示发布成功
        """
        if not self._mqtt:
            _LOGGER.warning("MQTT 客户端未初始化")
            return False
        return await self._mqtt.async_publish_command(duid, command_dict, pv=pv)

    # ==================== MQTT 监听管理 ====================

    async def async_listen_devices(self, devices: list,
                                    on_dps_update=None,
                                    on_log=None,
                                    on_status=None) -> bool:
        """启动 MQTT 监听设备状态推送。

        创建 MQTT 客户端，连接服务器，订阅所有设备的 Topic。
        当 MQTT 认证失败（rc=5）时，自动刷新会话并用新凭据重连。

        Args:
            devices: RoborockDevice 实例列表
            on_dps_update: DPS 更新回调 async callback(duid, dps_dict)
            on_log: 日志回调 async callback(msg)
            on_status: 连接状态回调 async callback(status, duids_list)

        Returns:
            True 表示 MQTT 连接成功
        """
        if not self._rriot:
            _LOGGER.error("未登录，无法启动 MQTT 监听")
            return False

        # 保存设备和回调，供认证失败重连时使用
        self._mqtt_devices = devices
        self._mqtt_callbacks = {
            "on_dps_update": on_dps_update,
            "on_log": on_log,
            "on_status": on_status,
        }

        # 首次连接
        if not await self._async_create_and_connect_mqtt():
            # 首次连接失败，可能是缓存的 rriot 过期，尝试刷新会话后重连
            _LOGGER.info("MQTT 首次连接失败，尝试刷新会话后重连...")
            try:
                refreshed = await self.async_refresh_session()
            except Exception as e:
                _LOGGER.error("会话刷新异常: %s", e)
                refreshed = False

            if refreshed:
                if await self._async_create_and_connect_mqtt():
                    # 订阅所有设备
                    await self._async_subscribe_all_devices(devices)
                    return True
                _LOGGER.error("刷新会话后 MQTT 仍连接失败")
            else:
                _LOGGER.error("会话刷新失败，MQTT 无法重连")
            return False

        # 订阅所有设备
        await self._async_subscribe_all_devices(devices)
        return True

    async def _async_create_and_connect_mqtt(self) -> bool:
        """创建 MQTT 客户端并连接。

        Returns:
            True 表示连接成功
        """
        cb = self._mqtt_callbacks

        # 打印凭据诊断信息
        from .mqtt_client import _log_mqtt_creds_debug
        _LOGGER.info("MQTT 凭据: rriot.u=%s..., rriot.s=%s..., rriot.k=%s...",
                      self._rriot.get("u", "")[:4],
                      self._rriot.get("s", "")[:4],
                      self._rriot.get("k", "")[:4])

        self._mqtt = RoborockMQTTClient(
            self._hass,
            self._rriot,
            on_dps_update=cb.get("on_dps_update"),
            on_log=cb.get("on_log"),
            on_status=cb.get("on_status"),
            on_auth_failure=self._async_on_mqtt_auth_failure,
            time_delta=self._hawk.time_delta,
        )

        connected = await self._mqtt.async_connect()
        if not connected:
            _LOGGER.error("MQTT 连接失败")
            return False

        return True

    async def _async_subscribe_all_devices(self, devices: list):
        """订阅所有设备的 MQTT Topic。

        Args:
            devices: RoborockDevice 实例列表
        """
        for device in devices:
            try:
                await self._mqtt.async_subscribe_device(
                    device.duid, device.local_key
                )
            except Exception as e:
                _LOGGER.error("订阅设备 %s 失败: %s", device.duid, e)

    async def _async_on_mqtt_auth_failure(self):
        """MQTT 认证失败回调：刷新会话并用新凭据重连。

        此方法在 HA 事件循环中执行（通过 call_soon_threadsafe）。
        """
        _LOGGER.info("MQTT 认证失败，正在刷新会话...")

        # 停止当前 MQTT 客户端
        if self._mqtt:
            await self._mqtt.async_disconnect()
            self._mqtt = None

        # 刷新会话（重新登录获取新 rriot）
        try:
            refreshed = await self.async_refresh_session()
        except Exception as e:
            _LOGGER.error("会话刷新异常: %s", e)
            refreshed = False

        if not refreshed:
            _LOGGER.error("会话刷新失败，MQTT 无法重连")
            return

        _LOGGER.info("会话刷新成功，用新凭据重连 MQTT")

        # 用新凭据重连
        try:
            if not await self._async_create_and_connect_mqtt():
                _LOGGER.error("MQTT 用新凭据重连仍失败")
                return

            # 重新订阅所有设备
            devices = getattr(self, "_mqtt_devices", [])
            await self._async_subscribe_all_devices(devices)
            _LOGGER.info("MQTT 重连成功，已重新订阅 %d 个设备", len(devices))
        except Exception as e:
            _LOGGER.error("MQTT 重连异常: %s", e)

    async def async_stop_mqtt(self):
        """停止 MQTT 监听。"""
        if self._mqtt:
            await self._mqtt.async_disconnect()
            self._mqtt = None

    # ==================== 插件加载 ====================

    async def async_load_plugins(self, locale: str = None) -> dict:
        """扫描并加载所有本地插件。

        Args:
            locale: 插件解析语言，为 None 时根据国家自动确定

        Returns:
            {plugin_hash: PluginData} 字典
        """
        if locale is None:
            locale = CountryConfig.get_locale(self._country)
        return await self._plugin_loader.async_load_all_plugins(locale)

    def get_plugin_for_device(self, product_id: str) -> Optional[PluginData]:
        """根据设备 productId 获取对应插件。

        Args:
            product_id: 设备产品 ID，如 "roborock.wm.a114"

        Returns:
            PluginData 实例，无匹配时返回 None
        """
        return self._plugin_loader.get_plugin_for_device(product_id)

    async def async_load_plugin_for_device(self, device: RoborockDevice) -> bool:
        """为设备加载对应插件并绑定。

        匹配逻辑（按优先级）：
        1. product_schema.model → PluginLoader 类别匹配（如 "roborock.wm.a114"）
        2. product_schema.category → PluginLoader 类别匹配（如 "roborock.wm"）
        3. device.productId → PluginLoader 精确/类别匹配
        4. 回退到第一个可用插件

        productId 通常是 UUID 格式（如 "67VAmq0x6LV3T06AnG6Euc"），
        无法直接匹配产品类别，所以优先使用 schema 中的 model 和 category。

        Args:
            device: RoborockDevice 实例

        Returns:
            True 表示成功加载插件
        """
        # 构建匹配候选列表：model 和 category 优先于 productId
        match_candidates = []
        schema = device.product_schema
        if schema:
            model = schema.get("model", "")
            category = schema.get("category", "")
            if model:
                match_candidates.append(model)
            if category:
                match_candidates.append(category)
            _LOGGER.info(
                "设备 %s 产品 Schema: id=%s, model=%s, category=%s, name=%s",
                device.name, device.product_id, model, category,
                schema.get("name"),
            )
        # productId 最后尝试（通常是 UUID，不太可能匹配，但保留以防万一）
        if device.product_id:
            match_candidates.append(device.product_id)

        # 先用严格匹配（不回退），逐个尝试候选标识
        plugin_data = None
        matched_by = ""
        for candidate in match_candidates:
            plugin_data = self._plugin_loader.get_plugin_strict(candidate)
            if plugin_data:
                matched_by = candidate
                _LOGGER.info(
                    "设备 %s 使用标识 '%s' 精确/类别匹配到插件: %s",
                    device.name, candidate, plugin_data.hash,
                )
                break

        # 严格匹配失败，回退到第一个可用插件
        if not plugin_data and self._plugin_loader._plugins:
            plugin_data = next(iter(self._plugin_loader._plugins.values()))
            _LOGGER.info(
                "设备 %s 所有候选标识均未匹配，回退到插件: %s",
                device.name, plugin_data.hash,
            )

        _LOGGER.info(
            "设备 %s (productId=%s, duid=%s) 插件匹配结果: %s",
            device.name, device.product_id, device.duid,
            plugin_data.hash if plugin_data else "无",
        )
        if plugin_data:
            device.set_plugin(plugin_data)
            _LOGGER.info(
                "设备 %s 已绑定插件: %s (程序=%d, 状态=%d, 模式=%d)",
                device.name, plugin_data.hash,
                len(plugin_data.dp_programs),
                len(plugin_data.dp_status),
                len(plugin_data.dp_mode),
            )
            # 打印属性摘要
            select_attrs = [a for a in device.attributes if a.platform == "select" and a.options]
            _LOGGER.info(
                "设备 %s 属性: 总计=%d, 选择器=%d (有选项), 开关=%d",
                device.name, len(device.attributes),
                len(select_attrs),
                len([a for a in device.attributes if a.platform == "switch"]),
            )
            return True
        else:
            _LOGGER.warning(
                "设备 %s 未找到匹配插件 (productId=%s)，使用内置静态定义",
                device.name, device.product_id,
            )
            # 使用空 PluginData 触发内置回退
            device.set_plugin(PluginData())
            return False

    # ==================== 设备创建辅助 ====================

    async def async_discover_devices(self) -> list:
        """发现设备并创建 RoborockDevice 实例。

        调用 get_home_devices 获取设备列表，
        为每个设备创建 RoborockDevice 实例并加载插件。

        Returns:
            RoborockDevice 实例列表
        """
        home_data = await self.async_get_home_devices()

        devices_data = home_data.get("devices", [])
        products_data = home_data.get("products", [])
        product_schema = {p.get("id"): p for p in products_data}

        _LOGGER.info("发现 %d 台设备, %d 个产品", len(devices_data), len(products_data))

        # 打印产品 Schema 摘要，帮助排查 productId 匹配问题
        for prod in products_data:
            _LOGGER.info(
                "产品 Schema: id=%s, name=%s, model=%s, category=%s, keys=%s",
                prod.get("id"),
                prod.get("name"),
                prod.get("model"),
                prod.get("category"),
                list(prod.keys()),
            )

        devices = []
        for dev_data in devices_data:
            product_id = dev_data.get("productId", "")
            schema = product_schema.get(product_id, {})
            device = RoborockDevice(self, dev_data, schema)

            # 从 HTTP API 响应中提取设备实时状态，填充 DP 缓存。
            # GET /v4/user/homes/{rrHomeId} 的响应中每个设备包含 deviceStatus 字段，
            # 包含当前所有 DP 值。MQTT 仅推送状态变更，不推送全量状态，
            # 因此首次加载必须从 HTTP 获取初始状态，否则实体显示"未知"。
            device_status = dev_data.get("deviceStatus", {})
            if device_status:
                device.update_dp_status(device_status)
                _LOGGER.info(
                    "设备 %s 从 HTTP 加载初始状态: %d 个 DP 值",
                    device.name, len(device_status),
                )
            else:
                _LOGGER.info(
                    "设备 %s HTTP 响应中无 deviceStatus，DP 缓存为空",
                    device.name,
                )

            _LOGGER.info(
                "设备原始数据: duid=%s, productId=%s, name=%s, pv=%s, "
                "schema_keys=%s, schema_model=%s, schema_category=%s",
                device.duid,
                device.product_id,
                device.name,
                device.pv,
                list(schema.keys()) if schema else [],
                schema.get("model"),
                schema.get("category"),
            )
            devices.append(device)

        return devices

    # ==================== 组合启动命令 ====================

    def build_start_command(self, device: RoborockDevice, mode: int = None, program: int = None, optional_params: dict = None) -> dict:
        """构建组合启动命令 (DP200+DP204+DP205 + 可选参数)。

        模拟 JS 插件 DPM.startWith 的批量发送行为。
        逆向发现 App 的 startWith 总是发送 Start/Mode/Program，
        其余参数仅在非 null 时才包含。

        参数值来源:
        - Mode/Program: 传入的参数值（从 HA 实体当前状态读取）
        - 可选参数: 传入的 optional_params 字典，或从设备状态读取

        Args:
            device: RoborockDevice 实例
            mode: 模式值 (DP 204)，None 时从设备状态读取
            program: 程序值 (DP 205)，None 时从设备状态读取
            optional_params: 可选参数字典 {dp_id: value}，None 时从设备状态读取

        Returns:
            {dp_id_str: value} 格式的命令字典
        """
        command = {"200": 1}  # DP200: Start

        # DP 204: Mode — 优先使用传入参数，否则从设备状态读取
        if mode is not None:
            command["204"] = mode
        else:
            mode_val = device.get_dp_value("204")
            command["204"] = mode_val if mode_val is not None else 1

        # DP 205: Program — 优先使用传入参数，否则从设备状态读取
        if program is not None:
            command["205"] = program
        else:
            prog_val = device.get_dp_value("205")
            if prog_val is not None:
                command["205"] = prog_val

        # 可选参数: 优先使用传入的参数，否则从设备状态读取
        if optional_params is not None:
            # 使用传入的可选参数（从 HA 实体状态收集）
            for dp_id, val in optional_params.items():
                if val is not None:
                    command[dp_id] = val
        else:
            # 从设备状态读取可选参数
            from .dp_definitions import get_start_optional_dps
            optional_dps = get_start_optional_dps(device.plugin_data)
            for dp_id in optional_dps:
                val = device.get_dp_value(dp_id)
                if val is not None:
                    command[dp_id] = val

        _LOGGER.info("组合启动命令: %s -> %s", device.name, command)
        return command

    async def async_start_wash(self, device: RoborockDevice, mode: int = None, program: int = None) -> bool:
        """启动洗涤 - 发送组合 DP 命令，MQTT 优先。

        参考 washer_dps_manager.js 的 startWith 方法，
        批量发送启动和参数设置命令。

        设备固件要求 start(DP200) 通过 MQTT publishDps 才能生效，
        HTTP API 虽能送达但设备可能不会真正启动，因此 MQTT 优先。

        Args:
            device: RoborockDevice 实例
            mode: 模式值 (DP 204)，None 时从设备状态读取
            program: 程序值 (DP 205)，None 时从设备状态读取

        Returns:
            True 表示发送成功
        """
        command = self.build_start_command(device, mode=mode, program=program)
        return await self.async_send_start_command(device, command)

    async def async_send_start_command(self, device: RoborockDevice, command: dict) -> bool:
        """发送启动命令 — MQTT 优先（与 APP 路径一致），HTTP 备选。

        设备固件要求 start(DP200) 通过 MQTT publishDps 才能生效，
        HTTP API 虽能送达但设备可能不会真正启动。

        Args:
            device: RoborockDevice 实例
            command: 启动命令字典

        Returns:
            True 表示发送成功
        """
        duid = device.duid

        # MQTT 优先（与 APP 的 DPM.publishDps 路径一致）
        if self._mqtt and self._mqtt.connected:
            mqtt_ok = await self.async_send_device_command_mqtt(duid, command, pv=device.pv)
            if mqtt_ok:
                _LOGGER.info("启动命令已通过 MQTT 发送: %s", duid)
                return True
            _LOGGER.info("MQTT 发送失败，回退到 HTTP API")

        # HTTP 备选
        try:
            await self.async_send_device_command(duid, command)
            _LOGGER.info("启动命令已通过 HTTP API 发送: %s", duid)
            return True
        except Exception as e:
            _LOGGER.error("启动命令发送失败: %s", e)
            return False

    async def async_start_wash_with_params(
        self, duid: str, program: int, mode: int,
        temperature: int = None, rinse: int = None, spin: int = None,
        soak: int = None, drying_mode: int = None,
    ) -> dict:
        """启动洗涤 - 指定参数的组合命令（HTTP API）。

        当需要手动指定启动参数时使用此方法，
        而非从设备当前状态读取。

        Args:
            duid: 设备唯一标识符
            program: 洗涤程序值 (DP 205)
            mode: 洗涤模式值 (DP 204)
            temperature: 水温值 (DP 207)，可选
            rinse: 漂洗次数值 (DP 208)，可选
            spin: 转速值 (DP 209)，可选
            soak: 浸泡值 (DP 233)，可选
            drying_mode: 烘干模式值 (DP 210)，可选

        Returns:
            命令响应 JSON
        """
        command = {
            "200": 1,        # Start = True
            "204": mode,     # Mode
            "205": program,  # Program
        }
        if soak is not None:
            command["233"] = soak
        if temperature is not None:
            command["207"] = temperature
        if rinse is not None:
            command["208"] = rinse
        if spin is not None:
            command["209"] = spin
        if drying_mode is not None:
            command["210"] = drying_mode

        return await self.async_send_device_command(duid, command)

    async def async_stop_wash(self, duid: str) -> dict:
        """停止洗涤（DP 200 = 0）。

        Args:
            duid: 设备唯一标识符

        Returns:
            命令响应 JSON
        """
        return await self.async_send_device_command(duid, {"200": 0})

    async def async_pause_wash(self, duid: str) -> dict:
        """暂停洗涤（DP 201 = 1）。

        Args:
            duid: 设备唯一标识符

        Returns:
            命令响应 JSON
        """
        return await self.async_send_device_command(duid, {"201": 1})

    async def async_continue_wash(self, duid: str) -> dict:
        """继续洗涤（DP 201 = 0），从暂停状态恢复。

        Args:
            duid: 设备唯一标识符

        Returns:
            命令响应 JSON
        """
        return await self.async_send_device_command(duid, {"201": 0})

    async def async_shutdown_wash(self, duid: str) -> dict:
        """关机（DP 202 = 1）。

        Args:
            duid: 设备唯一标识符

        Returns:
            命令响应 JSON
        """
        return await self.async_send_device_command(duid, {"202": 1})
