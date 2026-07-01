# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 国家配置模块。

本模块实现国家→区域/区号/域名/语言的映射，支持四区域服务器集群
（cniot/euiot/usiot/ruiot）的自动切换。

区域映射通过 Roborock 服务端 API `/api/v1/country/list` 动态获取，
API 不可用时使用内置回退表。

特别注意：中国香港 (HK)、中国澳门 (MO)、中国台湾 (TW)、
日本 (JP)、韩国 (KR) 均属于 us 区域，而非 cn 或 eu。
"""

import base64
import gzip
import json
import logging
from typing import Optional

_LOGGER = logging.getLogger(__name__)


# ==================== 国家→手机区号映射 ====================
# 从 APP 内 country_code.json / phoneCodeList.plist 提取

COUNTRY_PHONE_CODE = {
    "CN": "86", "HK": "852", "TW": "886", "US": "1", "GB": "44",
    "DE": "49", "FR": "33", "JP": "81", "KR": "82", "RU": "7",
    "AU": "61", "SG": "65", "MY": "60", "TH": "66", "VN": "84",
    "ID": "62", "IN": "91", "IT": "39", "ES": "34", "PT": "351",
    "BR": "55", "MX": "52", "AR": "54", "CL": "56", "CO": "57",
    "PE": "51", "VE": "58", "EC": "593", "PY": "595", "UY": "598",
    "BO": "591", "PR": "1787", "BB": "1246", "AW": "297", "SR": "597",
    "GT": "502", "MO": "853", "MM": "95", "NZ": "64", "PH": "63",
    "CA": "1", "AT": "43", "CH": "41", "SE": "46", "NO": "47",
    "DK": "45", "FI": "358", "PL": "48", "CZ": "420", "HU": "36",
    "GR": "30", "IE": "353", "RO": "40", "BG": "359", "HR": "385",
    "SK": "421", "LT": "370", "LV": "371", "EE": "372", "SI": "386",
    "TR": "90", "IL": "972", "AE": "971", "SA": "966", "QA": "974",
    "KW": "965", "BH": "973", "OM": "968", "JO": "962", "EG": "20",
    "MA": "212", "ZA": "27", "NG": "234", "KE": "254", "NL": "31",
    "BE": "32", "UA": "380", "BY": "375", "KZ": "7",
}


# ==================== 国家→插件解析语言映射 ====================
# 基于 APP Setting.plist 支持的 35 种语言

COUNTRY_LOCALE = {
    "CN": "zh-Hans", "HK": "zh-Hant", "MO": "zh-Hant", "TW": "zh-Hant",
    "JP": "ja", "KR": "ko", "US": "en", "GB": "en", "AU": "en",
    "NZ": "en", "CA": "en", "DE": "de", "AT": "de", "CH": "de",
    "FR": "fr", "ES": "es", "MX": "es-LA", "AR": "es-LA",
    "BR": "pt", "PT": "pt", "IT": "it", "RU": "ru", "UA": "uk",
    "BY": "ru", "KZ": "ru", "PL": "pl", "CZ": "cs", "SK": "sk",
    "HU": "hu", "RO": "ro", "TR": "tr", "IL": "he", "AE": "ar",
    "SA": "ar", "TH": "th", "VN": "vi", "ID": "id", "MY": "ms",
    "NL": "nl", "BE": "nl", "SE": "sv", "NO": "nb", "DK": "da",
    "FI": "fi", "LT": "lt", "LV": "lv", "EE": "et",
}


class CountryConfig:
    """国家配置：联动手机区号、登录域名、插件解析语言。

    区域映射通过 Roborock 服务端 API 动态获取，而非硬编码。
    API: GET https://cniot.roborock.com/api/v1/country/list
    """

    # 四个服务器区域（IDA逆向确认）
    REGIONS = {
        "cn": {"host": "https://cniot.roborock.com", "name": "中国大陆"},
        "eu": {"host": "https://euiot.roborock.com", "name": "欧洲/中东/非洲"},
        "us": {"host": "https://usiot.roborock.com", "name": "美洲/亚太"},
        "ru": {"host": "https://ruiot.roborock.com", "name": "俄罗斯"},
    }

    # 国家→区域映射（从 /api/v1/country/list 动态获取，以下为内置回退表）
    # 注意：HK、MO、TW、JP、KR 属于 us 区域，不属于 cn 或 eu
    COUNTRY_REGION_FALLBACK = {
        # cn 区域 (1个国家)
        "CN": "cn",
        # ru 区域 (1个国家)
        "RU": "ru",
        # us 区域 (30个国家)
        "AR": "us", "AW": "us", "BB": "us", "BO": "us", "BR": "us",
        "CA": "us", "CL": "us", "CO": "us", "EC": "us", "GT": "us",
        "HK": "us", "ID": "us", "JP": "us", "KR": "us", "MM": "us",
        "MO": "us", "MX": "us", "MY": "us", "NZ": "us", "PE": "us",
        "PH": "us", "PR": "us", "PY": "us", "SR": "us", "TH": "us",
        "TW": "us", "US": "us", "UY": "us", "VE": "us", "VN": "us",
        # 其余145个国家默认为 eu 区域
    }

    # 动态获取的国家列表缓存
    _country_list_cache: Optional[list] = None
    _country_map: Optional[dict] = None

    @classmethod
    async def fetch_country_list(cls, session) -> bool:
        """从服务端获取国家-区域映射表。

        GET https://cniot.roborock.com/api/v1/country/list
        返回 GZIP 压缩的 base64 编码 JSON，解压后包含 177 个国家的区域归属。
        成功后更新 _country_map 缓存。

        Args:
            session: aiohttp ClientSession 实例

        Returns:
            True 表示获取成功，False 表示失败（使用回退表）
        """
        try:
            url = "https://cniot.roborock.com/api/v1/country/list"
            headers = {"User-Agent": "Roborock/6.2.0 (iOS)", "Accept-Encoding": "gzip"}
            async with session.get(url, headers=headers) as resp:
                raw = await resp.read()
                if raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                data = json.loads(raw)
                compressed = base64.b64decode(data["data"]["d"])
                if compressed[:2] == b"\x1f\x8b":
                    decompressed = gzip.decompress(compressed)
                else:
                    decompressed = compressed
                inner = json.loads(decompressed.decode("utf-8"))
                cls._country_list_cache = inner["countries"]
                cls._country_map = {c["abbr"]: c for c in inner["countries"]}
                _LOGGER.info("获取到 %d 个国家的区域映射", len(cls._country_map))
                return True
        except Exception as e:
            _LOGGER.warning("获取国家列表失败，使用内置回退表: %s", e)
            return False

    @classmethod
    def get_region(cls, country_abbr: str) -> str:
        """国家ISO编码→区域标识 (cn/eu/us/ru)。

        优先从动态缓存查询，回退到内置表，未知国家默认 eu。

        Args:
            country_abbr: 国家 ISO 编码，如 "CN"、"DE"

        Returns:
            区域标识字符串："cn"、"eu"、"us" 或 "ru"
        """
        if cls._country_map and country_abbr in cls._country_map:
            return cls._country_map[country_abbr]["region"]
        if country_abbr in cls.COUNTRY_REGION_FALLBACK:
            return cls.COUNTRY_REGION_FALLBACK[country_abbr]
        return "eu"

    @classmethod
    def get_login_host(cls, country_abbr: str) -> str:
        """国家ISO编码→登录域名。

        Args:
            country_abbr: 国家 ISO 编码

        Returns:
            对应区域的登录域名 URL，如 "https://cniot.roborock.com"
        """
        region = cls.get_region(country_abbr)
        return cls.REGIONS.get(region, cls.REGIONS["eu"])["host"]

    @classmethod
    def get_phone_code(cls, country_abbr: str) -> str:
        """国家ISO编码→手机区号。

        优先从动态缓存查询，回退到本地映射表。

        Args:
            country_abbr: 国家 ISO 编码

        Returns:
            手机区号字符串，如 "86"、" "1"
        """
        if cls._country_map and country_abbr in cls._country_map:
            return cls._country_map[country_abbr]["code"]
        return COUNTRY_PHONE_CODE.get(country_abbr, "1")

    @classmethod
    def get_locale(cls, country_abbr: str) -> str:
        """国家ISO编码→插件解析语言。

        Args:
            country_abbr: 国家 ISO 编码

        Returns:
            语言代码，如 "zh-Hans"、"en"、"de"
        """
        return COUNTRY_LOCALE.get(country_abbr, "en")

    @classmethod
    def get_headers(cls, country_abbr: str) -> dict:
        """国家ISO编码→请求头。

        根据国家动态构造 header_clientlang、Accept-Language、header_countrycode。

        Args:
            country_abbr: 国家 ISO 编码

        Returns:
            请求头字典
        """
        locale = cls.get_locale(country_abbr)
        return {
            "header_clientlang": locale,
            "Accept-Language": f"{locale},{locale.split('-')[0]};q=0.9,en;q=0.8",
            "header_countrycode": cls.get_phone_code(country_abbr),
        }

    @classmethod
    def get_auth_methods(cls, country_abbr: str) -> dict:
        """国家ISO编码→支持的登录方式。

        Args:
            country_abbr: 国家 ISO 编码

        Returns:
            登录方式开关字典，如 {"mobile_pwd": True, "email_pwd": True}
        """
        if cls._country_map and country_abbr in cls._country_map:
            c = cls._country_map[country_abbr]
            return {
                "mobile_code": c.get("mobileCodeAuthEnabled", False),
                "mobile_pwd": c.get("mobilePwdAuthEnabled", True),
                "email_code": c.get("emailCodeAuthEnabled", False),
                "email_pwd": c.get("emailPwdAuthEnabled", True),
            }
        return {"mobile_pwd": True, "email_pwd": True}

    @classmethod
    def get_country_name(cls, country_abbr: str, country_names: dict = None) -> str:
        """获取国家中文名称。

        Args:
            country_abbr: 国家 ISO 编码
            country_names: 从 country_zh-Hans.json 加载的名称字典

        Returns:
            国家中文名称，如 "中国大陆"、"德国"
        """
        if country_names and country_abbr in country_names:
            return country_names[country_abbr]
        return country_abbr
