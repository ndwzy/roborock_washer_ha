# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 加密与认证模块。

本模块从 `roborock_crypto.py` 移植，适配 HA 异步环境。

核心类：
    RoborockCrypto: 密钥协商、AES-128-CBC 加解密、Mercy Header 构造
    RoborockHawk: Hawk HMAC-SHA256 签名、时间偏移校正
    RoborockSession: 会话缓存（使用 HA Store 替代文件缓存）

关键改造：
- 将 requests 同步调用改为 aiohttp 异步调用
- 会话缓存从 JSON 文件改为 HA 的 Store 存储框架
- AES 加解密通过 hass.async_add_executor_job 调度
- 登录域名根据用户选择的国家动态确定
- 请求头根据国家动态构造
"""

import base64
import hashlib
import hmac
import json
import random
import string
import time
from typing import Optional

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad


class RoborockCrypto:
    """石头科技加密解密工具类。

    实现 AES-128-CBC 加解密和密钥协商功能。
    对应 App 中的 RRSecretNetSessionManager。
    """

    AES_KEY_SIZE = 16
    AES_IV = b"\x00" * 16
    AES_MODE = AES.MODE_CBC
    RANDOM_STR_LENGTH = 16

    def __init__(self, secret_key: str = None, serial_key_s: str = None):
        """初始化加密工具。

        Args:
            secret_key: 服务端返回的密钥 k（如 "bsPwZZktGrANXsHR"）
            serial_key_s: 客户端随机串 s（如 "eA7Y8j5FdQ5Dmm5x"）
        """
        self._secret_key = secret_key
        self._serial_key_s = serial_key_s
        self._last_updated_ts = 0

    @property
    def secret_key(self) -> str:
        """服务端返回的原始密钥 k。"""
        return self._secret_key

    @property
    def serial_key_s(self) -> str:
        """客户端随机串 s。"""
        return self._serial_key_s

    @property
    def secret_key_aes(self) -> str:
        """AES 加密密钥（重排后的密钥）。

        重排逻辑: k[4:] + k[:4]
        示例: "bsPwZZktGrANXsHR" -> "ZZktGrANXsHRbsPw"
        """
        if not self._secret_key:
            raise ValueError("secret_key 未设置，请先进行密钥协商或手动设置")
        k = self._secret_key
        return k[4:] + k[:4]

    @property
    def last_updated_ts(self) -> float:
        """密钥协商时间戳。"""
        return self._last_updated_ts

    def set_keys(self, secret_key: str, serial_key_s: str,
                 last_updated_ts: float = None):
        """手动设置密钥（已知密钥时直接使用）。

        Args:
            secret_key: 服务端返回的密钥 k
            serial_key_s: 客户端随机串 s
            last_updated_ts: 密钥协商时间戳
        """
        self._secret_key = secret_key
        self._serial_key_s = serial_key_s
        if last_updated_ts is not None:
            self._last_updated_ts = last_updated_ts
        else:
            self._last_updated_ts = time.time()

    @staticmethod
    def generate_random_string(length: int = 16) -> str:
        """生成字母数字随机串。

        模拟 RRUtilCommon returnLetterAndNumberOfLength:

        Args:
            length: 字符串长度，默认 16

        Returns:
            随机字母数字字符串
        """
        chars = string.ascii_letters + string.digits
        return "".join(random.choice(chars) for _ in range(length))

    def encrypt_password(self, plaintext: str) -> str:
        """加密密码。

        流程: 明文 → UTF-8 → AES-128-CBC(密钥=secretKey_aes, IV=0, PKCS7) → Base64

        Args:
            plaintext: 密码明文

        Returns:
            Base64 编码的密文字符串
        """
        key_bytes = self.secret_key_aes.encode("utf-8")
        cipher = AES.new(key_bytes, self.AES_MODE, self.AES_IV)
        padded_data = pad(plaintext.encode("utf-8"), AES.block_size)
        encrypted = cipher.encrypt(padded_data)
        return base64.b64encode(encrypted).decode("utf-8")

    def decrypt_password(self, ciphertext_b64: str) -> str:
        """解密密码。

        Args:
            ciphertext_b64: Base64 编码的密文

        Returns:
            密码明文
        """
        key_bytes = self.secret_key_aes.encode("utf-8")
        cipher = AES.new(key_bytes, self.AES_MODE, self.AES_IV)
        decrypted = cipher.decrypt(base64.b64decode(ciphertext_b64))
        return unpad(decrypted, AES.block_size).decode("utf-8")

    def build_mercy_header(self) -> dict:
        """构造 Mercy Header。

        对应 createMercyHeader，返回包含 X-MERCY-K 和 X-MERCY-KS 的字典。

        Returns:
            包含 x-mercy-k 和 x-mercy-ks 的请求头字典

        Raises:
            ValueError: 如果 secret_key 或 serial_key_s 未设置
        """
        if not self._secret_key:
            raise ValueError("secret_key 未设置")
        if not self._serial_key_s:
            raise ValueError("serial_key_s 未设置")
        return {
            "x-mercy-k": self._secret_key,
            "x-mercy-ks": self._serial_key_s,
        }

    async def async_negotiate_key(self, session, host: str) -> bool:
        """异步执行密钥协商流程。

        向服务端 POST /api/v3/key/sign?s={random} 获取密钥。
        对应 refreshNetSession:

        Args:
            session: aiohttp ClientSession 实例
            host: API 主机地址（如 "https://cniot.roborock.com"）

        Returns:
            True 表示协商成功

        Raises:
            Exception: 协商失败时抛出异常
        """
        self._serial_key_s = self.generate_random_string(self.RANDOM_STR_LENGTH)
        url = f"{host}/api/v3/key/sign"

        async with session.post(url, params={"s": self._serial_key_s}, timeout=10) as resp:
            data = await resp.json()

        if data.get("code") == 200:
            self._secret_key = data["data"]["k"]
            self._last_updated_ts = time.time()
            return True
        else:
            raise Exception(f"密钥协商失败: {data}")


class RoborockHawk:
    """石头科技 Hawk 认证工具类。

    对应 RRSiriSmartSceneHttpManager 的签名逻辑。
    使用 HMAC-SHA256 进行请求签名。
    """

    NONCE_LENGTH = 6

    def __init__(self, iot_hash: str = None, iot_uuid: str = None,
                 iot_session: str = None, time_delta: float = 0):
        """初始化 Hawk 认证工具。

        Args:
            iot_hash: HMAC 签名密钥（来自 rriot.h 派生）
            iot_uuid: Hawk id 字段（对应 rriot.u）
            iot_session: Hawk s 字段（IoT 会话密钥，对应 rriot.s）
            time_delta: 服务端时间偏移量（秒）
        """
        self._iot_hash = iot_hash
        self._iot_uuid = iot_uuid
        self._iot_session = iot_session
        self._time_delta = time_delta
        self._iot_host = "https://api-cn.roborock.com"

    @property
    def iot_uuid(self) -> str:
        return self._iot_uuid

    @property
    def iot_session(self) -> str:
        return self._iot_session

    @property
    def iot_hash(self) -> str:
        return self._iot_hash

    @property
    def time_delta(self) -> float:
        return self._time_delta

    @property
    def iot_host(self) -> str:
        return self._iot_host

    def set_iot_host(self, host: str):
        """设置 IoT API 主机地址。

        从 rriot.r.a 获取对应区域的 API 域名。

        Args:
            host: IoT API 主机地址
        """
        if host:
            if not host.endswith("/"):
                host = host + "/"
            self._iot_host = host

    def set_credentials(self, iot_hash: str, iot_uuid: str,
                        iot_session: str, time_delta: float = 0):
        """手动设置 IoT 凭证。

        Args:
            iot_hash: HMAC 签名密钥
            iot_uuid: Hawk id 字段
            iot_session: Hawk s 字段
            time_delta: 服务端时间偏移量（秒）
        """
        self._iot_hash = iot_hash
        self._iot_uuid = iot_uuid
        self._iot_session = iot_session
        self._time_delta = time_delta

    def set_credentials_from_rriot(self, rriot: dict):
        """从登录响应的 rriot 对象设置凭证。

        rriot 结构: {"u":..., "s":..., "h":..., "k":..., "r":{...}}

        Args:
            rriot: 登录响应中的 rriot 字典
        """
        self._iot_uuid = rriot.get("u")
        self._iot_session = rriot.get("s")
        self._iot_hash = rriot.get("h")
        self._time_delta = 0

    def update_time_delta(self, server_ts: float):
        """从响应头 X-TIMESTAMP 更新时间偏移。

        对应 RRIoTHttpClient 中 setServerTs / setTimeDelta 逻辑。

        Args:
            server_ts: 服务端时间戳（秒）
        """
        import time
        local_ts = time.time()
        diff = server_ts - local_ts
        
        # 如果差值大于 4 小时，说明 server_ts 是北京时间（UTC+8）
        # 需要减去 8 小时转换为 UTC
        if abs(diff) > 3600 * 4:
            server_ts = server_ts - 3600 * 8
            _LOGGER.debug("[时间校正] 服务器时间戳是北京时间，已转换为 UTC")
        
        self._time_delta = server_ts - local_ts

    @staticmethod
    def _md5_lower(text: str) -> str:
        """计算字符串的 MD5 小写哈希。"""
        if not text:
            return ""
        return hashlib.md5(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _generate_nonce(length: int = 6) -> str:
        """生成随机 nonce。"""
        chars = string.ascii_letters + string.digits
        return "".join(random.choice(chars) for _ in range(length))

    def _correct_timestamp(self) -> int:
        """计算经服务端时间校正后的时间戳。"""
        return int(time.time() + self._time_delta)

    def generate_hawk_header(self, url: str, method: str = "GET",
                             body: str = None) -> str:
        """生成 Hawk 认证头。

        对应 RRSiriSmartSceneHttpManager getToken:bodyJson:headerDic:

        Args:
            url: 完整请求 URL
            method: HTTP 方法（GET/POST/PUT/DELETE）
            body: 请求体字符串（POST/PUT 时传入）

        Returns:
            Hawk 格式的 Authorization 头字符串
        """
        if not self._iot_hash:
            raise ValueError("iot_hash 未设置")
        if not self._iot_uuid:
            raise ValueError("iot_uuid 未设置")
        if not self._iot_session:
            raise ValueError("iot_session 未设置")

        from urllib.parse import urlparse
        parsed = urlparse(url)

        path = parsed.path or ""
        query = parsed.query or ""
        body_str = body or ""

        path_md5 = self._md5_lower(path) if path else ""
        query_md5 = self._md5_lower(query) if query else ""
        body_md5 = self._md5_lower(body_str) if body_str else ""

        payload = f"{path_md5}:{query_md5}:{body_md5}"

        nonce = self._generate_nonce(self.NONCE_LENGTH)
        ts = self._correct_timestamp()

        mac_message = f"{self._iot_uuid}:{self._iot_session}:{nonce}:{ts}:{payload}"

        mac = base64.b64encode(
            hmac.new(
                self._iot_hash.encode("utf-8"),
                mac_message.encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode("utf-8")

        return f"Hawk id={self._iot_uuid},s={self._iot_session},ts={ts},nonce={nonce},mac={mac}"


class RoborockSession:
    """石头科技会话缓存管理类。

    使用 HA 的 Store 存储框架替代原始的 JSON 文件缓存。
    模拟 App 中的持久化机制（RRUser.saveToUserDefault / readFromUserDefault）。

    缓存结构:
        {
            "login_time": float,
            "country": str,
            "country_code": str,
            "mobile": str,
            "password_enc": str,
            "token": str,
            "rruid": str,
            "rriot": dict,
            "secret_key": str,
            "serial_key_s": str,
            "key_updated_ts": float,
            "time_delta": float,
            "client_id": str
        }
    """

    def __init__(self, hass):
        """初始化会话缓存。

        不设主动 TTL，仅在请求收到 401 时被动触发重新登录/重新协商密钥
        （与 APP 的 logoutWhenTokenInvalid 行为一致）。

        Args:
            hass: HomeAssistant 实例
        """
        from ..const import STORAGE_SESSION
        from homeassistant.helpers.storage import Store

        self._hass = hass
        self._store = Store(hass, 1, STORAGE_SESSION)
        self._cache: Optional[dict] = None

    async def async_load(self) -> dict:
        """异步从 HA Store 加载缓存。

        Returns:
            缓存字典，无缓存时返回空字典
        """
        if self._cache is not None:
            return self._cache
        self._cache = await self._store.async_load() or {}
        return self._cache

    async def async_save(self, data: dict):
        """异步保存缓存到 HA Store。

        Args:
            data: 要缓存的会话数据字典
        """
        self._cache = data
        await self._store.async_save(data)

    async def async_clear(self):
        """异步清除缓存。"""
        self._cache = {}
        await self._store.async_remove()

    def is_token_valid(self, cache: dict = None) -> bool:
        """检查缓存中是否存在 token。

        不做 TTL 检查——Roborock 服务端不返回过期时间，
        APP 也是一直用到 401 才重新登录。此处仅检查 token 是否存在。
        真正的过期判断由服务端 401 响应触发（见 client._async_do_request）。

        Args:
            cache: 缓存字典，为 None 则使用已加载的缓存

        Returns:
            True 表示缓存中存在 token
        """
        cache = cache or self._cache or {}
        return bool(cache.get("token"))

    def is_key_valid(self, cache: dict = None) -> bool:
        """检查缓存中是否存在密钥。

        不做 TTL 检查——密钥一直使用直到登录时重新协商。
        此处仅检查 secret_key 是否存在。

        Args:
            cache: 缓存字典，为 None 则使用已加载的缓存

        Returns:
            True 表示缓存中存在密钥
        """
        cache = cache or self._cache or {}
        return bool(cache.get("secret_key"))
