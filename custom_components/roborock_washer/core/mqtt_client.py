# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - MQTT 客户端模块。

本模块从 `roborock_mqtt.py` 移植，适配 HA 异步环境。

核心功能：
- MQTT 连接（SSL/TLS，根据 rriot 中的 MQTT 地址连接）
- 二进制帧解析（PV + Seq + Nonce + Timestamp + Protocol + Data + CRC32）
- AES 解密（支持 PV "1.0"/"A01"/"B01" 三种版本）
- DPS 更新回调（protocol=102 JSON 格式）
- 加密命令帧构建与发布（protocol=101）

关键改造：
- paho-mqtt 回调与 HA 事件循环集成（通过 loop.call_soon_threadsafe）
- DPS 更新通过 HA 事件总线传播
- 自动重连机制
"""

import hashlib
import json
import logging
import struct
import ssl
import threading
import time
import random
from datetime import datetime
from typing import Callable, Optional

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None

try:
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import pad, unpad
    AES_AVAILABLE = True
except ImportError:
    AES_AVAILABLE = False

_LOGGER = logging.getLogger(__name__)

# 协议类型名称映射
PROTOCOL_NAMES = {
    1: "ConnectAck",
    3: "PingResp",
    4: "Publish",
    6: "Blob",
    7: "Map",
    102: "DPS更新(JSON)",
    200: "OTA-下载中",
    201: "OTA-已下载",
    202: "OTA-安装中",
    300: "地图传输开始",
    301: "地图传输结束",
    500: "设备上线/状态变更",
    702: "DPS更新(Protobuf)",
}


def compute_mqtt_credentials(rriot: dict) -> dict:
    """从 rriot 对象计算 MQTT 认证参数。

    逆向分析结论：
        clientID = userName = md5(rriot.u + ":" + rriot.k)[2:10]
        password = md5(rriot.s + ":" + rriot.k)[16:32]

    Args:
        rriot: dict，包含 u/s/h/k/r 字段

    Returns:
        dict with keys: client_id, username, password, host, port, tls, uuid
    """
    uuid = rriot.get("u", "")
    session = rriot.get("s", "")
    local_key = rriot.get("k", "")
    mqtt_url = rriot.get("r", {}).get("m", "")

    raw_user = f"{uuid}:{local_key}"
    md5_user = hashlib.md5(raw_user.encode("utf-8")).hexdigest()
    username = md5_user[2:10]

    raw_pass = f"{session}:{local_key}"
    md5_pass = hashlib.md5(raw_pass.encode("utf-8")).hexdigest()
    password = md5_pass[16:32]

    client_id = username

    host = "mqtt-cn.roborock.com"
    port = 443
    tls = True
    if mqtt_url:
        url_clean = mqtt_url.replace("ssl://", "").replace("mqtt://", "")
        parts = url_clean.split(":")
        host = parts[0]
        if len(parts) > 1:
            port = int(parts[1])
        tls = "ssl" in mqtt_url or port == 443

    return {
        "client_id": client_id,
        "username": username,
        "password": password,
        "host": host,
        "port": port,
        "tls": tls,
        "uuid": uuid,
    }


def _log_mqtt_creds_debug(creds: dict, rriot: dict):
    """打印 MQTT 凭据诊断信息（脱敏）。

    Args:
        creds: 计算出的 MQTT 凭据
        rriot: 原始 rriot 对象
    """
    uuid = rriot.get("u", "")
    session = rriot.get("s", "")
    key = rriot.get("k", "")
    mqtt_url = rriot.get("r", {}).get("m", "")

    _LOGGER.info(
        "MQTT 凭据诊断: host=%s:%d, tls=%s, mqtt_url=%s, "
        "rriot.u=%s...(%d chars), rriot.s=%s...(%d chars), rriot.k=%s...(%d chars), "
        "client_id=%s..., username=%s..., password=%s...",
        creds["host"], creds["port"], creds["tls"], mqtt_url,
        uuid[:4] if uuid else "(empty)", len(uuid),
        session[:4] if session else "(empty)", len(session),
        key[:4] if key else "(empty)", len(key),
        creds["client_id"][:4], creds["username"][:4], creds["password"][:4],
    )


def build_subscribe_topic(uuid: str, username: str, duid: str) -> str:
    """构建订阅 Topic: rr/m/o/{uuid}/{userName}/{duid}"""
    return f"rr/m/o/{uuid}/{username}/{duid}"


def build_publish_topic(uuid: str, username: str, duid: str) -> str:
    """构建发布 Topic: rr/m/i/{uuid}/{userName}/{duid}"""
    return f"rr/m/i/{uuid}/{username}/{duid}"


def _crc32(data: bytes) -> int:
    """计算 CRC32。"""
    import binascii
    return binascii.crc32(data) & 0xFFFFFFFF


def parse_mqtt_frame(data: bytes) -> Optional[dict]:
    """解析 MQTT 二进制帧 (RRIoTDeviceMQTTFrame)。

    帧格式 (Big-Endian):
        Offset  Size  Field
        0       3     PV (协议版本字符串, 如 "1.0")
        3       4     seq (int32 BE)
        7       4     nonce (int32 BE)
        11      4     timestamp (int32 BE)
        15      2     protocol (int16 BE)
        17      2     dataLen (int16 BE)
        19      N     data
        19+N    4     CRC32

    Args:
        data: 原始 MQTT 消息体

    Returns:
        帧信息字典，解析失败返回 None
    """
    if len(data) < 19 + 4:
        return None

    try:
        pv = data[0:3].decode("ascii", errors="replace")
        seq = struct.unpack(">I", data[3:7])[0]
        nonce = struct.unpack(">I", data[7:11])[0]
        timestamp = struct.unpack(">I", data[11:15])[0]
        protocol = struct.unpack(">H", data[15:17])[0]
        data_len = struct.unpack(">H", data[17:19])[0]
        payload = data[19:19 + data_len]

        if len(data) >= 19 + data_len + 4:
            crc_stored = struct.unpack(">I", data[19 + data_len:19 + data_len + 4])[0]
            crc_calc = _crc32(data[0:19 + data_len])
            crc_ok = crc_stored == crc_calc
        else:
            crc_stored = 0
            crc_ok = False

        return {
            "pv": pv,
            "seq": seq,
            "nonce": nonce,
            "timestamp": timestamp,
            "protocol": protocol,
            "data_len": data_len,
            "data": payload,
            "crc_ok": crc_ok,
            "crc_stored": crc_stored,
            "raw_len": len(data),
        }
    except Exception:
        return None


def compute_iv_from_nonce(nonce: int) -> str:
    """从 nonce 计算 AES-CBC IV (PV=A01 版本)。

    逆向 transformKeyToIv: 方法:
    1. nonce 转 big-endian 4 字节 → hex string
    2. 拼接固定后缀 "726f626f726f636b2d67a6d6da"
    3. MD5 哈希
    4. 取 [8:24] (16 字符)作为 IV
    """
    nonce_hex = struct.pack(">I", nonce).hex()
    combined = nonce_hex + "726f626f726f636b2d67a6d6da"
    md5_hash = hashlib.md5(combined.encode("utf-8")).hexdigest()
    iv = md5_hash[8:24]
    return iv


def _get_aes_key_bytes(device_key: str) -> bytes:
    """将 device_key 转为 16 字节 AES-128 密钥。"""
    key_bytes = device_key.encode("utf-8")
    if len(key_bytes) < 16:
        key_bytes = key_bytes + b"\x00" * (16 - len(key_bytes))
    return key_bytes[:16]


def decrypt_payload(data: bytes, pv: str, nonce: int, device_key: str) -> Optional[bytes]:
    """解密 MQTT 报文数据负载。

    根据 PV 版本选择解密方式:
    - PV "1.0": AES-128-ECB, PKCS7
    - PV "A01": AES-128-CBC, PKCS7, iv=compute_iv_from_nonce(nonce)
    - PV "B01": AES-128-CBC, PKCS7, iv=compute_iv_from_nonce(nonce)

    Args:
        data: 加密的数据
        pv: 协议版本
        nonce: 帧中的 nonce 字段
        device_key: 设备 localKey

    Returns:
        解密后的数据，失败返回 None
    """
    if not AES_AVAILABLE or not device_key:
        return None

    try:
        key_bytes = _get_aes_key_bytes(device_key)

        if pv in ("A01", "B01"):
            iv_str = compute_iv_from_nonce(nonce)
            iv_bytes = iv_str.encode("utf-8")[:16]
            cipher = AES.new(key_bytes, AES.MODE_CBC, iv_bytes)
            return unpad(cipher.decrypt(data), AES.block_size)

        elif pv == "1.0":
            cipher = AES.new(key_bytes, AES.MODE_ECB)
            return unpad(cipher.decrypt(data), AES.block_size)

        else:
            return None
    except Exception:
        return None


def encrypt_payload(data: bytes, pv: str, nonce: int, device_key: str) -> Optional[bytes]:
    """加密 MQTT 命令数据（用于发布控制命令）。

    与 decrypt_payload 互逆。

    Args:
        data: 明文数据 (JSON)
        pv: 协议版本
        nonce: 帧中的 nonce 字段
        device_key: 设备 localKey

    Returns:
        加密后的数据，失败返回 None
    """
    if not AES_AVAILABLE or not device_key:
        return None

    try:
        key_bytes = _get_aes_key_bytes(device_key)

        if pv in ("A01", "B01"):
            iv_str = compute_iv_from_nonce(nonce)
            iv_bytes = iv_str.encode("utf-8")[:16]
            cipher = AES.new(key_bytes, AES.MODE_CBC, iv_bytes)
            return cipher.encrypt(pad(data, AES.block_size))

        elif pv == "1.0":
            cipher = AES.new(key_bytes, AES.MODE_ECB)
            return cipher.encrypt(pad(data, AES.block_size))

        else:
            return None
    except Exception:
        return None


def build_command_frame(command_dict: dict, pv: str, device_key: str,
                        seq: int = None, nonce: int = None,
                        timestamp: int = None, time_delta: float = 0) -> Optional[bytes]:
    """构建加密的 MQTT 控制命令二进制帧。

    逆向 RRIoTDeviceMQTTFrame.wireFormatFrame:
    PV(3) + Seq(4) + Nonce(4) + TS(4) + Protocol(2) + Len(2) + EncryptedData + CRC32(4)
    Protocol = 101 (发送 DPS 命令)

    Args:
        command_dict: DP 命令字典，如 {"200": 1}
        pv: 协议版本
        device_key: 设备 localKey
        seq: 序列号（可选，自动生成）
        nonce: nonce（可选，自动生成）
        timestamp: 帧头时间戳（可选，自动使用校正时间）
        time_delta: 服务器时间偏移（秒）

    Returns:
        完整的二进制帧，失败返回 None
    """
    if seq is None:
        seq = random.randint(1, 0x7FFFFFFF)
    if nonce is None:
        nonce = random.randint(1, 0x7FFFFFFF)

    local_timestamp = int(time.time())
    if timestamp is None:
        timestamp = int(time.time() + time_delta)

    _LOGGER.debug("[MQTT] 时间: local=%s, server=%s, delta=%s", local_timestamp, timestamp, time_delta)

    payload = json.dumps(
         {"dps": command_dict, "t": local_timestamp},
         separators=(",", ":"),
         sort_keys=True,
     ).encode("utf-8")

    encrypted = encrypt_payload(payload, pv, nonce, device_key)
    if encrypted is None:
        return None

    frame = bytearray()
    frame.extend(pv.encode("ascii"))
    frame.extend(struct.pack(">I", seq))
    frame.extend(struct.pack(">I", nonce))
    frame.extend(struct.pack(">I", timestamp))
    frame.extend(struct.pack(">H", 101))  # Protocol: DPS command
    frame.extend(struct.pack(">H", len(encrypted)))
    frame.extend(encrypted)
    crc = _crc32(bytes(frame))
    frame.extend(struct.pack(">I", crc))

    return bytes(frame)


class RoborockMQTTClient:
    """石头科技 MQTT 客户端（HA 异步环境适配）。

    paho-mqtt 在独立线程运行，通过 loop.call_soon_threadsafe
    与 HA 事件循环通信。DPS 更新通过事件总线传播。

    用法:
        client = RoborockMQTTClient(hass, rriot, on_dps_update=callback)
        await client.async_connect()
        await client.async_subscribe_device(duid, device_key)
    """

    def __init__(self, hass, rriot: dict,
                 on_dps_update: Callable = None,
                 on_log: Callable = None,
                 on_status: Callable = None,
                 on_auth_failure: Callable = None,
                 time_delta: float = 0):
        """初始化 MQTT 客户端。

        Args:
            hass: HomeAssistant 实例
            rriot: rriot 对象（从登录响应获取）
            on_dps_update: DPS 更新回调 async callback(duid, dps_dict)
            on_log: 日志回调 async callback(msg)
            on_status: 连接状态回调 async callback(status, duids_list)
            on_auth_failure: MQTT 认证失败回调 async callback() -> bool
                返回 True 表示已成功刷新凭据，调用方应重建 MQTT 连接
            time_delta: 服务器时间偏移（秒）
        """
        if mqtt is None:
            raise ImportError("paho-mqtt 未安装")

        self._hass = hass
        self._rriot = rriot
        self._creds = compute_mqtt_credentials(rriot)
        self._time_delta = time_delta
        self._on_dps_update = on_dps_update
        self._on_log = on_log
        self._on_status = on_status
        self._on_auth_failure = on_auth_failure

        self._client: Optional[mqtt.Client] = None
        self._connected = False
        self._auth_failed = False  # 标记是否因认证失败而断开
        self._subscribed_duids: dict = {}  # {duid: device_key}
        self._detected_pv: Optional[str] = None
        self._lock = threading.Lock()
        self._ssl_verify_failed = False  # 标记默认 SSL 是否已失败

    @property
    def connected(self) -> bool:
        """MQTT 连接状态。"""
        return self._connected

    @property
    def detected_pv(self) -> Optional[str]:
        """从设备消息中自动检测的 PV 版本。"""
        return self._detected_pv

    def _log(self, msg: str):
        """记录日志。"""
        if self._on_log:
            self._hass.loop.call_soon_threadsafe(
                lambda: self._hass.async_create_task(self._on_log(msg))
            )
        else:
            _LOGGER.debug(msg)

    async def async_connect(self) -> bool:
        """异步连接 MQTT 服务器。

        SSL 策略：优先使用默认 SSL 上下文（验证证书），
        连接失败时降级到不验证证书（仅验证加密通道）。

        Returns:
            True 表示连接成功
        """
        import asyncio
        creds = self._creds
        _LOGGER.info("MQTT 连接: %s:%d (TLS=%s)", creds["host"], creds["port"], creds["tls"])

        # 第一次尝试：使用默认 SSL 上下文（验证证书）
        if await self._async_create_and_connect(creds, ssl_verify=True):
            if await self._wait_for_connection():
                _LOGGER.info("MQTT 连接成功（SSL 证书验证）")
                return True
            _LOGGER.warning("MQTT 默认 SSL 连接失败，降级到不验证证书")
            self._cleanup_client()

        # 第二次尝试：不验证证书（仍加密）
        if creds["tls"]:
            self._ssl_verify_failed = True
            if await self._async_create_and_connect(creds, ssl_verify=False):
                if await self._wait_for_connection():
                    _LOGGER.info("MQTT 连接成功（SSL 不验证证书）")
                    return True
                _LOGGER.error("MQTT 连接失败（不验证证书模式）")
                self._cleanup_client()
        else:
            _LOGGER.error("MQTT 连接失败（非 TLS 模式）")

        return False

    async def _async_create_and_connect(self, creds: dict, ssl_verify: bool = True) -> bool:
        """异步创建 MQTT 客户端并发起连接。

        将 SSL 上下文创建和 TCP 连接放到 executor 中执行，
        避免阻塞 HA 事件循环。

        Args:
            creds: MQTT 认证参数
            ssl_verify: 是否验证 SSL 证书

        Returns:
            True 表示客户端已创建并开始连接
        """
        return await self._hass.async_add_executor_job(
            self._create_and_connect, creds, ssl_verify
        )

    def _create_and_connect(self, creds: dict, ssl_verify: bool = True) -> bool:
        """创建 MQTT 客户端并发起连接（同步，在 executor 中执行）。

        Args:
            creds: MQTT 认证参数
            ssl_verify: 是否验证 SSL 证书

        Returns:
            True 表示客户端已创建并开始连接
        """
        try:
            self._client = mqtt.Client(
                client_id=creds["client_id"],
                clean_session=True,
                protocol=mqtt.MQTTv311,
            )
            self._client.username_pw_set(creds["username"], creds["password"])

            if creds["tls"]:
                ctx = ssl.create_default_context()
                if not ssl_verify:
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                self._client.tls_set_context(ctx)

            self._client.on_connect = self._on_connect
            self._client.on_disconnect = self._on_disconnect
            self._client.on_message = self._on_message
            self._client.on_subscribe = self._on_subscribe

            self._client.reconnect_delay_set(min_delay=5, max_delay=60)

            self._client.connect(creds["host"], creds["port"], keepalive=60)
            self._client.loop_start()
            return True
        except Exception as e:
            _LOGGER.error("MQTT 客户端创建/连接失败: %s", e)
            self._client = None
            return False

    async def _wait_for_connection(self, timeout: float = 5.0) -> bool:
        """等待 MQTT 连接建立。

        Args:
            timeout: 超时时间（秒）

        Returns:
            True 表示已连接
        """
        import asyncio
        interval = 0.1
        for _ in range(int(timeout / interval)):
            if self._connected:
                return True
            await asyncio.sleep(interval)
        return False

    def _cleanup_client(self):
        """清理 MQTT 客户端资源。"""
        if self._client:
            self._client.loop_stop()
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
            self._connected = False

    async def async_subscribe_device(self, duid: str, device_key: str):
        """异步订阅设备状态变更 Topic。

        Args:
            duid: 设备 DUID
            device_key: 设备 localKey（用于解密报文）
        """
        creds = self._creds
        topic = build_subscribe_topic(creds["uuid"], creds["username"], duid)
        _LOGGER.info("订阅 Topic: %s", topic)

        self._subscribed_duids[duid] = device_key
        self._client.subscribe(topic, qos=1)

    async def async_unsubscribe_device(self, duid: str):
        """异步取消订阅设备。

        Args:
            duid: 设备 DUID
        """
        creds = self._creds
        topic = build_subscribe_topic(creds["uuid"], creds["username"], duid)
        _LOGGER.info("取消订阅: %s", topic)
        self._client.unsubscribe(topic)
        self._subscribed_duids.pop(duid, None)

    def update_credentials(self, rriot: dict):
        """用新的 rriot 更新 MQTT 凭据（不重连）。

        在会话刷新后调用，更新内部凭据，然后通过 async_reconnect 重连。

        Args:
            rriot: 新的 rriot 对象
        """
        self._rriot = rriot
        self._creds = compute_mqtt_credentials(rriot)
        self._auth_failed = False
        _LOGGER.info("MQTT 凭据已更新（rriot.u=%s...）",
                      rriot.get("u", "")[:4])

    async def async_reconnect(self) -> bool:
        """用更新后的凭据重新连接 MQTT。

        先清理旧连接，再用新凭据创建客户端并连接。
        保留已订阅设备列表，重连后自动重新订阅。

        Returns:
            True 表示重连成功
        """
        _LOGGER.info("MQTT 正在用新凭据重连...")

        # 清理旧客户端
        self._cleanup_client()

        # 用新凭据连接
        return await self.async_connect()

    async def async_disconnect(self):
        """异步断开 MQTT 连接。"""
        if self._client:
            _LOGGER.info("MQTT 断开连接...")
            self._subscribed_duids.clear()
            self._client.loop_stop()
            self._client.disconnect()
            self._client = None
            self._connected = False

    async def async_publish_command(self, duid: str, command_dict: dict,
                                    pv: str = None) -> bool:
        """异步通过 MQTT 发布加密控制命令。

        构建完整的二进制帧并发布到 rr/m/i/{uuid}/{username}/{duid}。

        Args:
            duid: 设备 DUID
            command_dict: DP 命令字典，如 {"200": 1}
            pv: 协议版本（优先使用 detected_pv，默认 A01）

        Returns:
            True 表示发布成功
        """
        if not self._connected or not self._client:
            _LOGGER.warning("MQTT 未连接，无法发布命令")
            return False

        device_key = self._subscribed_duids.get(duid)
        if not device_key:
            _LOGGER.warning("设备 %s 未订阅，无法发布命令", duid)
            return False

        effective_pv = self._detected_pv or pv or "A01"

        creds = self._creds
        topic = build_publish_topic(creds["uuid"], creds["username"], duid)

        frame_data = await self._hass.async_add_executor_job(
            build_command_frame, command_dict, effective_pv, device_key,
            None, None, None, self._time_delta
        )

        if frame_data is None:
            _LOGGER.error("MQTT 发布失败: 构建加密帧失败")
            return False

        _LOGGER.debug(
            "[MQTT] 发布命令: %s -> %s (PV=%s, %dB)",
            json.dumps(command_dict, ensure_ascii=False), duid, effective_pv, len(frame_data)
        )
        info = self._client.publish(topic, frame_data, qos=1)
        return True

    # ==================== MQTT 回调（在 paho 线程中执行） ====================

    def _on_connect(self, client, userdata, flags, rc):
        """连接成功回调（含重连后的自动重新订阅）。"""
        if rc == 0:
            self._connected = True
            self._auth_failed = False
            _LOGGER.info("MQTT 连接成功!")

            # 重连后自动重新订阅所有设备（clean_session=True 时订阅会丢失）
            creds = self._creds
            for duid, device_key in self._subscribed_duids.items():
                topic = build_subscribe_topic(creds["uuid"], creds["username"], duid)
                client.subscribe(topic, qos=1)
                _LOGGER.info("重新订阅: %s", topic)

            # 通知 HA 侧连接状态恢复
            self._fire_status("online")
        else:
            rc_msgs = {
                1: "协议版本不支持",
                2: "Client ID 被拒绝",
                3: "服务器不可用",
                4: "用户名或密码错误",
                5: "未授权",
            }
            _LOGGER.error("MQTT 连接失败: %s (rc=%d)", rc_msgs.get(rc, "未知"), rc)

            # rc=4 或 rc=5 表示认证失败，停止 paho 自动重连并通知上层刷新凭据
            if rc in (4, 5):
                self._auth_failed = True
                _LOGGER.warning(
                    "MQTT 认证失败 (rc=%d)，停止自动重连，等待会话刷新后重试", rc,
                )
                # 停止 paho 的自动重连
                try:
                    client.reconnect_delay_set(min_delay=999999, max_delay=999999)
                except Exception:
                    pass

                # 通知 HA 侧触发会话刷新
                if self._on_auth_failure:
                    try:
                        self._hass.loop.call_soon_threadsafe(
                            lambda: self._hass.async_create_task(
                                self._on_auth_failure()
                            )
                        )
                    except Exception as e:
                        _LOGGER.debug("MQTT 认证失败通知失败: %s", e)

    def _on_disconnect(self, client, userdata, rc):
        """断开连接回调。"""
        was_connected = self._connected
        self._connected = False
        if rc != 0:
            _LOGGER.info("MQTT 意外断开 (rc=%d)，将自动重连...", rc)
        else:
            _LOGGER.info("MQTT 已正常断开")

        # 仅在之前已连接的情况下通知 offline（避免连接阶段失败的误报）
        if was_connected:
            self._fire_status("offline")

    def _fire_status(self, status: str):
        """通过 call_soon_threadsafe 通知 HA 侧 MQTT 连接状态变更。

        Args:
            status: "online" 或 "offline"
        """
        if self._on_status:
            duids = list(self._subscribed_duids.keys())
            try:
                self._hass.loop.call_soon_threadsafe(
                    lambda: self._hass.async_create_task(
                        self._on_status(status, duids)
                    )
                )
            except Exception as e:
                _LOGGER.debug("MQTT 状态通知失败: %s", e)

    def _on_subscribe(self, client, userdata, mid, granted_qos):
        """订阅成功回调。"""
        _LOGGER.info("MQTT 订阅成功 (QoS=%d)", granted_qos)

    def _on_message(self, client, userdata, msg):
        """收到消息回调。

        在 paho-mqtt 的线程中执行，通过 call_soon_threadsafe
        将 DPS 更新传递到 HA 事件循环。
        """
        topic = msg.topic
        data = msg.payload

        frame = parse_mqtt_frame(data)
        duid = None

        # 自动检测 PV 版本
        if frame and frame["pv"]:
            old_pv = self._detected_pv
            self._detected_pv = frame["pv"]
            if old_pv and old_pv != frame["pv"]:
                _LOGGER.info("MQTT PV 版本变更: %s -> %s", old_pv, frame["pv"])

        # 从 topic 提取 duid
        parts = topic.split("/")
        if len(parts) >= 6:
            duid = parts[-1]

        # 获取设备 key
        device_key = self._subscribed_duids.get(duid, "") if duid else ""

        # 解密数据
        decrypted = None
        if frame and frame["data"] and device_key:
            decrypted = decrypt_payload(
                frame["data"], frame["pv"], frame["nonce"], device_key
            )

        # 如果解密成功且是 DPS 更新，解析并回调
        if frame and frame["protocol"] == 102:
            payload_to_parse = decrypted if decrypted else frame["data"]
            if payload_to_parse:
                try:
                    text = payload_to_parse.decode("utf-8")
                    json_obj = json.loads(text)
                    if "dps" in json_obj and duid:
                        _LOGGER.debug(
                            "MQTT DPS 更新: %s -> %s",
                            duid,
                            json.dumps(json_obj["dps"], ensure_ascii=False),
                        )
                        # 通过 call_soon_threadsafe 传递到 HA 事件循环
                        if self._on_dps_update:
                            self._hass.loop.call_soon_threadsafe(
                                lambda: self._hass.async_create_task(
                                    self._on_dps_update(duid, json_obj["dps"])
                                )
                            )
                except (json.JSONDecodeError, UnicodeDecodeError) as e:
                    _LOGGER.debug("MQTT DPS 解析失败: %s", e)
