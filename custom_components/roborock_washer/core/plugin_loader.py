# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - 插件加载器。

本模块从 `roborock_bundle_analyzer.py` 移植核心解析逻辑，
适配 HA 异步环境。

负责加载 React Native 插件 Bundle（index.ios.bundle），
提取 DP 协议常量（程序枚举、状态枚举、模式枚举等），
管理多插件适配。

关键改造：
- 文件 I/O 和正则匹配通过 hass.async_add_executor_job 异步执行
- 解析结果缓存在 PluginData 对象中，避免重复解析
- 签名验证可选（HA 环境下不强制验证，但保留接口）
- 解析结果缓存到 HA Store
"""

import hashlib
import json
import logging
import os
import re
from typing import Dict, List, Optional

_LOGGER = logging.getLogger(__name__)

# RSA-2048 公钥（App 内嵌，用于验证插件签名）
DEFAULT_PUB_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAvQxqqxB+QmLlknnjfdpD
opiWpugFRgYn182bM0vNs4NZzxfx6W9NoSTIYE6wR084ieyV1s1kDAGPTYIlpmDO
mBuFyMrEO1qpLp+Kl9/pAYGpDAFxJjfZFWm5IiTZ3+7yf4SPm9xFIN0xWB+A86Lq
Dpe3aDq2yMo7HvduePNzjmdW9druNInP13Br3n6j6sL7AHDrIFVkBI/RUHoASpRK
L2yns9bJPG80mYZp6lo3MDzAUbV+1uVuptUTbv8J77nl46iKAg80SnmHlBmEA/zk
l8A0xCCmtq+uSml1uQNXp+Hzdd6LLmyyPxZtiKdSkfDQGGnV6XPtPAb0AOLgatE5
RwIDAQAB
-----END PUBLIC KEY-----"""

SIGNATURE_SIZE = 256


class PluginData:
    """插件解析结果容器。

    存储从 Bundle 中提取的所有协议常量和枚举映射。

    Attributes:
        hash: 插件 hash（如 "8f1d582973de4e41a73fc2ea305e17da"）
        bundle_path: Bundle 文件路径
        product_id: 数字产品 ID（如 357）
        version: 插件版本号（如 2286）
        api_level: Bundle apiLevel（如 10028）
        plugin_type: 插件类型（如 "DEVICE"）
        dp_programs: 程序枚举 {程序名: 程序值}
        dp_status: 状态枚举 {状态名: 状态值}
        dp_mode: 模式枚举 {模式名: 模式值}
        dpm_methods: DPM 方法名列表
        dpm_cache_fields: DPM.cache 字段名列表
        dp_references: DP 引用上下文 {dp_id: [上下文片段]}
        enum_map: roborock.*.json 枚举定义 {dp_id: [{"value": v, "desc": str}]}
        schema_map: Schema DP 属性定义
        device_errors: 错误码定义 {error_code: {"title": str, "detail": str}}
        dryer_start_errors: 洗烘联动启动错误码 {code: {"title": str}}
    """

    def __init__(self, plugin_hash: str = "", bundle_path: str = ""):
        self.hash = plugin_hash
        self.bundle_path = bundle_path
        self.product_id = None
        self.version = 0
        self.bundle_md5 = ""
        self.locale = "zh-Hans"  # 插件解析语言，影响 enum_map 描述选取
        self.api_level = 0       # Bundle apiLevel（如 10028）
        self.plugin_type = ""    # 插件类型（如 "DEVICE"）

        # 从 Bundle 提取的协议常量
        self.dp_programs: Dict[str, int] = {}
        self.dp_status: Dict[str, int] = {}
        self.dp_mode: Dict[str, int] = {}
        self.dp_temperature: Dict[str, int] = {}
        self.dp_rinse: Dict[str, int] = {}
        self.dp_spin: Dict[str, int] = {}
        self.dp_drying_mode: Dict[str, int] = {}
        self.dp_soak: Dict[str, int] = {}
        self.dp_dry_and_care: Dict[str, int] = {}
        self.dp_dry_method: Dict[str, int] = {}
        self.dp_steam: Dict[str, int] = {}
        self.dpm_methods: List[str] = []
        self.dpm_cache_fields: List[str] = []
        self.dp_references: Dict[int, List[str]] = {}

        # 从 roborock.*.json 加载的枚举定义
        self.enum_map: Dict[int, list] = {}

        # 从 Schema 加载的 DP 属性定义
        self.schema_map: Dict[str, dict] = {}

        # 错误码定义
        self.device_errors: Dict[int, dict] = {}
        self.dryer_start_errors: Dict[int, dict] = {}

        # 从 Bundle publishConfig 提取的产品映射
        # {model: {"alias": str, "target": str, "id_cn": int, "id_eu": int, ...}}
        self.product_models: Dict[str, dict] = {}

        # 从 Bundle 提取的转速 RPM 映射
        self.rotation_speed: Dict[str, int] = {}  # RotationSpeed 枚举 {name: rpm}
        self.dp_spin_display_map: Dict[int, int] = {}  # {DPSpin值: RPM值}

    def get_program_options(self) -> list:
        """获取程序选项列表（用于 Select 实体）。

        Returns:
            [{"value": v, "name": k}, ...] 按值排序
        """
        return [
            {"value": v, "name": k}
            for k, v in sorted(
                ((k, v) for k, v in self.dp_programs.items() if v is not None),
                key=lambda x: x[1],
            )
        ]

    def get_status_name(self, status_value: int) -> Optional[str]:
        """根据状态值获取本地化名称。

        优先从 enum_map 获取本地化描述（来自 roborock.wm.json），
        未找到时返回 None，由调用方回退到内置定义。

        Args:
            status_value: 状态值

        Returns:
            本地化状态名称，未找到时返回 None
        """
        # 优先从 enum_map 获取本地化描述
        status_enums = self.enum_map.get(203, [])
        for entry in status_enums:
            if entry["value"] == status_value:
                desc = entry.get("desc", "")
                if desc:
                    return desc
        # 未找到本地化描述，返回 None 让调用方回退到内置定义
        return None

    def get_error_description(self, error_code: int) -> dict:
        """根据错误码获取标题和详细说明。

        Args:
            error_code: DP 220 返回的错误码数值

        Returns:
            {"title": str, "detail": str}，未知错误码返回默认提示
        """
        err = self.device_errors.get(error_code)
        if err:
            return err
        return {"title": f"未知错误({error_code})", "detail": ""}


class PluginLoader:
    """石头科技 RN 插件加载器。

    负责加载插件 Bundle、提取 DP 协议常量、管理多插件。

    插件搜索优先级：
    1. 集成自带 plugins 目录
    2. HA 安装目录下 custom_components/roborock_washer/plugins
    """

    def __init__(self, hass):
        """初始化插件加载器。

        Args:
            hass: HomeAssistant 实例
        """
        self._hass = hass
        self._plugins: Dict[str, PluginData] = {}  # {plugin_hash: PluginData}
        self._product_map: Dict[str, str] = {}  # {product_id: plugin_hash}

    async def async_load_plugin(self, plugin_path: str, locale: str = "zh-Hans") -> PluginData:
        """加载单个插件 Bundle 并解析。

        在 executor 中执行 Bundle 解析（CPU 密集），避免阻塞 HA 事件循环。

        Args:
            plugin_path: 插件目录路径
            locale: 插件解析语言（如 "zh-Hans"、"en"）

        Returns:
            PluginData: 包含解析后的 DP 常量、枚举映射等
        """
        # 确定 bundle 文件路径
        bundle_path = os.path.join(plugin_path, "index.ios.bundle")
        if not os.path.isfile(bundle_path):
            raise FileNotFoundError(f"Bundle 文件不存在: {bundle_path}")

        # 计算 hash
        plugin_hash = os.path.basename(os.path.normpath(plugin_path))

        # 检查缓存
        cached = await self._async_load_cache(plugin_hash, bundle_path)
        if cached:
            _LOGGER.info(
                "使用插件缓存: %s (程序=%d, 状态=%d, 模式=%d, enum_map=%d)",
                plugin_hash,
                len(cached.dp_programs),
                len(cached.dp_status),
                len(cached.dp_mode),
                len(cached.enum_map),
            )
            # 验证缓存中的枚举值是否有效
            for name, val in cached.dp_mode.items():
                if val is None:
                    _LOGGER.warning("缓存中的 DPMode.%s 值为 None（缓存可能过期）", name)
            for name, val in cached.dp_programs.items():
                if val is None:
                    _LOGGER.warning("缓存中的 DPProgram.%s 值为 None（缓存可能过期）", name)

            # 如果 locale 变化，重新加载枚举映射
            if cached.locale != locale:
                _LOGGER.info(
                    "locale 变化 (%s → %s)，重新加载枚举映射",
                    cached.locale, locale,
                )
                cached.locale = locale
                await self._async_load_enum_map(cached)
                await self._async_save_cache(cached)

            self._plugins[plugin_hash] = cached
            return cached

        # 在 executor 中解析 Bundle
        plugin_data = await self._hass.async_add_executor_job(
            self._parse_bundle_sync, bundle_path, plugin_hash, locale
        )

        # 加载 roborock.*.json 枚举定义
        await self._async_load_enum_map(plugin_data)

        # 缓存解析结果
        await self._async_save_cache(plugin_data)
        self._plugins[plugin_hash] = plugin_data

        _LOGGER.info(
            "插件加载完成: %s (程序=%d, 状态=%d, 模式=%d, 水温=%d, 漂洗=%d, "
            "转速=%d, 烘干=%d, 浸泡=%d, 护理=%d, 烘干方法=%d, 蒸汽=%d, "
            "错误码=%d, enum_map=%d, 产品型号=%d)",
            plugin_hash,
            len(plugin_data.dp_programs),
            len(plugin_data.dp_status),
            len(plugin_data.dp_mode),
            len(plugin_data.dp_temperature),
            len(plugin_data.dp_rinse),
            len(plugin_data.dp_spin),
            len(plugin_data.dp_drying_mode),
            len(plugin_data.dp_soak),
            len(plugin_data.dp_dry_and_care),
            len(plugin_data.dp_dry_method),
            len(plugin_data.dp_steam),
            len(plugin_data.device_errors),
            len(plugin_data.enum_map),
            len(plugin_data.product_models),
        )
        # 打印解析到的枚举值摘要
        if plugin_data.dp_mode:
            _LOGGER.debug("DPMode 枚举: %s", dict(plugin_data.dp_mode))
        if plugin_data.dp_programs:
            _LOGGER.debug(
                "DPProgram 枚举 (%d 项): %s",
                len(plugin_data.dp_programs),
                list(plugin_data.dp_programs.items())[:5],
            )
        return plugin_data

    def _parse_bundle_sync(self, bundle_path: str, plugin_hash: str,
                           locale: str) -> PluginData:
        """同步解析 Bundle（在 executor 中执行）。

        Args:
            bundle_path: Bundle 文件路径
            plugin_hash: 插件 hash
            locale: 解析语言

        Returns:
            PluginData 实例
        """
        with open(bundle_path, "rb") as f:
            bundle_data = f.read()
        bundle_text = bundle_data.decode("utf-8", errors="ignore")

        plugin_data = PluginData(plugin_hash=plugin_hash, bundle_path=bundle_path)
        plugin_data.bundle_md5 = hashlib.md5(bundle_data).hexdigest()
        plugin_data.locale = locale

        # 提取 DP 枚举常量
        plugin_data.dp_programs = self._extract_dp_programs(bundle_text)
        plugin_data.dp_status = self._extract_dp_status(bundle_text)
        plugin_data.dp_mode = self._extract_dp_mode(bundle_text)
        plugin_data.dp_temperature = self._extract_ts_enum(bundle_text, "DPTemperature")
        plugin_data.dp_rinse = self._extract_ts_enum(bundle_text, "DPRinse")
        plugin_data.dp_spin = self._extract_ts_enum(bundle_text, "DPSpin")
        plugin_data.dp_drying_mode = self._extract_ts_enum(bundle_text, "DPDryingMode")
        plugin_data.dp_soak = self._extract_ts_enum(bundle_text, "DPSoak")
        plugin_data.dp_dry_and_care = self._extract_ts_enum(bundle_text, "DPDryAndCare")
        plugin_data.dp_dry_method = self._extract_ts_enum(bundle_text, "DPDryMethod")
        plugin_data.dp_steam = self._extract_ts_enum(bundle_text, "DPSteam")
        plugin_data.dpm_methods = self._extract_dpm_methods(bundle_text)
        plugin_data.dpm_cache_fields = self._extract_dpm_cache_fields(bundle_text)
        plugin_data.dp_references = self._extract_dp_references(bundle_text)

        # 提取错误码
        plugin_data.device_errors = self._extract_device_errors(bundle_text, locale)
        plugin_data.dryer_start_errors = self._extract_dryer_start_errors(bundle_text, locale)

        # 提取 publishConfig 产品映射和插件元信息
        plugin_data.product_models = self._extract_publish_config(bundle_text)
        self._extract_plugin_meta(bundle_text, plugin_data)

        # 提取转速 RPM 映射（RotationSpeed 枚举 + DPSpin→RPM 映射）
        plugin_data.rotation_speed = self._extract_ts_enum(bundle_text, "RotationSpeed")
        plugin_data.dp_spin_display_map = self._extract_spin_display_map(bundle_text, plugin_data)

        return plugin_data

    def _extract_publish_config(self, bundle_text: str) -> Dict[str, dict]:
        """从 Bundle 中提取 publishConfig 产品映射表。

        Bundle 中以 JSON 对象形式定义：
            publishConfig:{products:[{target:"washer",alias:"H1C",model:"a114",v1:{id_cn:357},...}]}

        Returns:
            {model: {"alias": str, "target": str, "id_cn": int, "id_eu": int, ...}}
        """
        result = {}

        # 定位 publishConfig
        idx = bundle_text.find("publishConfig:")
        if idx < 0:
            return result

        # 从 publishConfig: 后面找到完整的 {products:[...]} 对象
        # 用花括号匹配提取
        brace_start = bundle_text.find("{", idx)
        if brace_start < 0:
            return result

        depth = 0
        brace_end = brace_start
        for i in range(brace_start, min(len(bundle_text), brace_start + 20000)):
            if bundle_text[i] == "{":
                depth += 1
            elif bundle_text[i] == "}":
                depth -= 1
                if depth == 0:
                    brace_end = i + 1
                    break

        block = bundle_text[brace_start:brace_end]

        # 提取每个产品条目
        # 格式: {target:"washer",alias:"H1C",model:"a114",v1:{id_cn:357},v5:{id_cn:363}}
        # 用 split 分割每个产品条目，避免嵌套花括号导致正则截断
        entries = block.split('{target:"')
        for entry_text in entries[1:]:  # 跳过第一个（是 products:[ ）
            # 提取 target
            target_match = re.match(r'(\w+)"', entry_text)
            if not target_match:
                continue
            target = target_match.group(1)

            # 提取 alias
            alias_match = re.search(r'alias:"([^"]*)"', entry_text)
            if not alias_match:
                continue
            alias = alias_match.group(1)

            # 提取 model
            model_match = re.search(r'model:"([^"]*)"', entry_text)
            if not model_match:
                continue
            model = model_match.group(1)

            entry = {"alias": alias, "target": target}

            # 提取 v1 中的 id
            v1_match = re.search(r'v1:\{([^}]*)\}', entry_text)
            if v1_match:
                v1_str = v1_match.group(1)
                for field in ["id_cn", "id_eu", "id_us", "id_ru"]:
                    m = re.search(rf'{field}:(\d+)', v1_str)
                    if m:
                        entry[field] = int(m.group(1))

            # 提取 v5 中的 id
            v5_match = re.search(r'v5:\{([^}]*)\}', entry_text)
            if v5_match:
                v5_str = v5_match.group(1)
                for field in ["id_cn", "id_eu", "id_us", "id_ru"]:
                    m = re.search(rf'{field}:(\d+)', v5_str)
                    if m:
                        entry[f"v5_{field}"] = int(m.group(1))

            result[model] = entry

        if result:
            _LOGGER.info(
                "从 Bundle 提取 publishConfig: %d 个产品型号 (包括: %s)",
                len(result),
                ", ".join(f'{m}({info["alias"]})' for m, info in list(result.items())[:5]),
            )

        return result

    def _extract_plugin_meta(self, bundle_text: str, plugin_data: PluginData):
        """从 Bundle 中提取插件元信息（version、apiLevel、pluginType）。

        Bundle 中 publishConfig 模块导出对象包含：
            {target:"washer",package:"com.roborock.washer",...,
             apiLevel:10028,version:2286,pluginType:"DEVICE"}

        Args:
            bundle_text: Bundle 文本
            plugin_data: PluginData 实例，直接设置 version 和 api_level
        """
        # 在 publishConfig 附近查找 version 和 apiLevel
        idx = bundle_text.find("publishConfig:")
        if idx < 0:
            return

        # 在 publishConfig 之后 2000 字符内搜索
        search_end = min(len(bundle_text), idx + 20000)
        search_block = bundle_text[idx:search_end]

        version_match = re.search(r'apiLevel:(\d+),version:(\d+)', search_block)
        if version_match:
            plugin_data.api_level = int(version_match.group(1))
            plugin_data.version = int(version_match.group(2))
            _LOGGER.info(
                "插件元信息: version=%d, apiLevel=%d",
                plugin_data.version, plugin_data.api_level,
            )

        plugin_type_match = re.search(r'pluginType:"(\w+)"', search_block)
        if plugin_type_match:
            plugin_data.plugin_type = plugin_type_match.group(1)

    def _extract_ts_enum(self, bundle_text: str, enum_name: str) -> Dict[str, Optional[int]]:
        """从 Bundle 中提取 TypeScript 枚举定义。

        Bundle 中枚举以 IIFE 形式定义：
            _e.DPMode=(function(e){return e[e.Wash=1]="Wash",e[e.WashAndDry=2]="WashAndDry",...e})({})

        优先匹配此格式，回退到旧格式 DPMode.XXX = N。

        Args:
            bundle_text: Bundle 文本
            enum_name: 枚举类型名，如 "DPMode"、"DPProgram"

        Returns:
            字典 {枚举名: 枚举值}，值可能为 None（引用了但未定义）
        """
        result = {}

        # 优先：TypeScript IIFE 枚举定义
        # _e.DPMode=(function(e){return e[e.Wash=1]="Wash",...e})({})
        iife_pattern = rf"_e\.{enum_name}=\(function\(e\)\{{return (.*?)\}}\)\(\{{\}}\)"
        iife_match = re.search(iife_pattern, bundle_text, re.DOTALL)
        if iife_match:
            inner = iife_match.group(1)
            # 匹配 e.Name=Value 格式
            pairs = re.findall(rf"e\.([A-Za-z_]\w*)=(\d+(?:\.\d+)?(?:[eE]\d+)?)", inner)
            for name, val in pairs:
                try:
                    result[name] = int(float(val))
                except (ValueError, TypeError):
                    continue
            if result:
                return result

        # 回退：旧格式引用 + 赋值
        refs = re.findall(rf"{enum_name}\.(\w+)", bundle_text)
        for name in sorted(set(refs)):
            val_match = re.search(rf"{enum_name}\.{name}\s*=\s*(\d+(?:\.\d+)?(?:[eE]\d+)?)", bundle_text)
            result[name] = int(float(val_match.group(1))) if val_match else None

        return result

    def _extract_spin_display_map(self, bundle_text: str,
                                   plugin_data: "PluginData") -> Dict[int, int]:
        """从 Bundle 提取 DPSpin → RotationSpeed RPM 映射。

        Bundle 中 dpSpinToRotationSpeed 函数将 DPSpin 枚举值（1-7）
        映射到 RotationSpeed 枚举的实际 RPM 值
        （0/400/600/800/1000/1200/1400）。

        Args:
            bundle_text: Bundle 文本
            plugin_data: PluginData 实例（需已提取 dp_spin 和 rotation_speed）

        Returns:
            {DPSpin值: RPM值} 字典
        """
        if not plugin_data.dp_spin or not plugin_data.rotation_speed:
            return {}

        idx = bundle_text.find("dpSpinToRotationSpeed=")
        if idx < 0:
            return {}

        func_body = bundle_text[idx:idx + 2000]

        mapping: Dict[int, int] = {}
        for match in re.finditer(r'DPSpin\.(\w+)\).*?r=\w+\.(\w+)', func_body):
            spin_name = match.group(1)
            speed_name = match.group(2)

            spin_val = plugin_data.dp_spin.get(spin_name)
            speed_val = plugin_data.rotation_speed.get(speed_name)

            if spin_val is not None and speed_val is not None:
                mapping[spin_val] = speed_val

        if mapping:
            _LOGGER.info("DPSpin → RPM 映射: %s", mapping)

        return mapping

    def _extract_dp_programs(self, bundle_text: str) -> Dict[str, Optional[int]]:
        """提取洗涤程序枚举 (DPProgram)。

        Returns:
            字典 {程序名: 程序值}
        """
        return self._extract_ts_enum(bundle_text, "DPProgram")

    def _extract_dp_status(self, bundle_text: str) -> Dict[str, Optional[int]]:
        """提取设备状态枚举 (DPStatus)。

        Returns:
            字典 {状态名: 状态值}
        """
        return self._extract_ts_enum(bundle_text, "DPStatus")

    def _extract_dp_mode(self, bundle_text: str) -> Dict[str, Optional[int]]:
        """提取设备模式枚举 (DPMode)。

        Returns:
            字典 {模式名: 模式值}
        """
        return self._extract_ts_enum(bundle_text, "DPMode")

    def _extract_dpm_methods(self, bundle_text: str) -> List[str]:
        """提取 DPM 方法名列表。

        DPM (Data Point Manager) 是插件中管理设备数据点的核心模块。
        方法如 DPM.start, DPM.stop, DPM.setTemperature 等。

        Returns:
            排序后的方法名列表
        """
        methods = re.findall(r"DPM\.([a-z][a-zA-Z]+)\s*\(", bundle_text)
        return sorted(set(methods))

    def _extract_dpm_cache_fields(self, bundle_text: str) -> List[str]:
        """提取 DPM.cache 字段名列表。

        Returns:
            排序后的字段名列表
        """
        fields = re.findall(r"DPM\.cache\.(\w+)", bundle_text)
        return sorted(set(fields))

    def _extract_dp_references(self, bundle_text: str) -> Dict[int, List[str]]:
        """提取 DP 编号在 Bundle 中的引用上下文。

        Returns:
            字典 {dpId: [context_snippet, ...]}
        """
        dp_refs = {}
        for m in re.finditer(r"""['"](\d{3,5})['"]""", bundle_text):
            num = int(m.group(1))
            if 200 <= num <= 10102:
                start = max(0, m.start() - 80)
                end = min(len(bundle_text), m.end() + 80)
                ctx = bundle_text[start:end].replace("\n", " ").strip()
                dp_refs.setdefault(num, []).append(ctx)
        return dp_refs

    def _extract_device_errors(self, bundle_text: str, locale: str = "zh-Hans") -> dict:
        """从 Bundle 中解析 DeviceErrors 对象和对应语言的错误文案。

        Args:
            bundle_text: index.ios.bundle 文件内容
            locale: 目标语言

        Returns:
            {error_code: {"title": str, "detail": str}} 字典
        """
        errors = {}

        idx = bundle_text.find("DeviceErrors=")
        if idx < 0:
            return errors

        # 花括号匹配提取完整对象
        brace_start = bundle_text.find("{", idx)
        depth = 0
        brace_end = brace_start
        for i in range(brace_start, min(len(bundle_text), brace_start + 30000)):
            if bundle_text[i] == "{":
                depth += 1
            elif bundle_text[i] == "}":
                depth -= 1
                if depth == 0:
                    brace_end = i + 1
                    break
        block = bundle_text[brace_start:brace_end]

        # 提取每个错误码条目的 code 和引用的 title_key/detail_key
        entry_pattern = re.compile(
            r"(\d+)\s*:\s*\{[^}]*?code\s*:\s*(\d+)"
            r"[^}]*?msg\s*:\s*.*?error_title_(\w+)"
            r"[^}]*?detail\s*:\s*.*?error_detail_(\w+)",
            re.DOTALL,
        )

        locale_titles = self._extract_locale_error_strings(bundle_text, locale, "title")
        locale_details = self._extract_locale_error_strings(bundle_text, locale, "detail")

        for entry_key, code, title_key, detail_key in entry_pattern.findall(block):
            title = locale_titles.get(title_key, f"E{code}")
            detail = locale_details.get(detail_key, "")
            errors[int(code)] = {"title": title, "detail": detail}

        return errors

    def _extract_locale_error_strings(self, bundle_text: str, locale: str,
                                      kind: str) -> dict:
        """从 Bundle 中提取指定语言的错误文案。

        Args:
            bundle_text: Bundle 文本
            locale: 'zh-Hans' 或 'en'
            kind: 'title' 或 'detail'

        Returns:
            {key: text} 如 {"1": "进水异常(E1)...", "2": "排水异常(E2)..."}
        """
        if locale == "zh-Hans":
            marker = "进水异常"
        elif locale == "en":
            marker = "Refill error (E1)"
        else:
            marker = "error_title_1"

        marker_idx = bundle_text.find(marker)
        if marker_idx < 0:
            return {}

        search_start = max(0, marker_idx - 8000)
        search_end = min(len(bundle_text), marker_idx + 15000)
        block = bundle_text[search_start:search_end]

        pattern = re.compile(
            r'error_{}_(\w+)\s*:\s*"((?:[^"\\]|\\.)*)"'.format(kind)
        )
        result = {}
        for m in pattern.finditer(block):
            key = m.group(1)
            val = m.group(2)
            try:
                val = val.encode("raw_unicode_escape").decode("unicode_escape")
            except Exception:
                pass
            result[key] = val

        return result

    def _extract_dryer_start_errors(self, bundle_text: str,
                                    locale: str = "zh-Hans") -> dict:
        """提取洗烘联动启动错误码（DP 265）。

        本地化字符串中定义了 start_dryer_error_N_title（N=1-7）。

        Returns:
            {code: {"title": str}} 字典
        """
        if locale == "zh-Hans":
            marker = "洗烘联动无法启动"
        else:
            marker = "start_dryer_error_1_title"

        marker_idx = bundle_text.find(marker)
        if marker_idx < 0:
            return {}

        search_start = max(0, marker_idx - 2000)
        search_end = min(len(bundle_text), marker_idx + 5000)
        block = bundle_text[search_start:search_end]

        pattern = re.compile(r'start_dryer_error_(\d+)_title\s*:\s*"((?:[^"\\]|\\.)*)"')
        result = {}
        for m in pattern.finditer(block):
            code = int(m.group(1))
            val = m.group(2)
            try:
                val = val.encode("raw_unicode_escape").decode("unicode_escape")
            except Exception:
                pass
            result[code] = {"title": val}

        return result

    async def _async_load_enum_map(self, plugin_data: PluginData):
        """加载 roborock.*.json 枚举定义。

        从集成目录（根目录或 data/ 子目录）加载 roborock.wm.json，
        将 DP 枚举的中文描述填充到 plugin_data.enum_map。

        Args:
            plugin_data: PluginData 实例
        """
        # 集成根目录：custom_components/roborock_washer/
        integration_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        json_path = os.path.join(integration_root, "roborock.wm.json")
        # 也检查集成目录下的 data 子目录
        if not os.path.isfile(json_path):
            json_path = os.path.join(integration_root, "data", "roborock.wm.json")

        if not os.path.isfile(json_path):
            _LOGGER.warning("roborock.wm.json 未找到，跳过枚举加载")
            return

        try:
            def _load_json():
                with open(json_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            data = await self._hass.async_add_executor_job(_load_json)
            self._parse_wm_json(data, plugin_data, plugin_data.locale)
        except Exception as e:
            _LOGGER.warning("加载 roborock.wm.json 失败: %s", e)

    def _parse_wm_json(self, data: dict, plugin_data: PluginData,
                       locale: str = "zh-Hans"):
        """解析 roborock.wm.json 到 enum_map。

        根据 locale 选择对应语言的描述，支持 roborock.wm.json 中
        所有多语言字段。

        Args:
            data: roborock.wm.json 解析后的字典
            plugin_data: PluginData 实例
            locale: 目标语言代码，如 "zh-Hans"、"en"、"de"
        """
        wm_data = data.get("data", {})
        for key, item in wm_data.items():
            dps = item.get("dps")
            if dps is None:
                continue
            values = item.get("value", [])
            enum_list = []
            for v in values:
                val = v.get("value", [])
                if isinstance(val, list) and len(val) > 0:
                    desc_dict = v.get("desc", {})
                    desc = self._get_localized_desc(desc_dict, locale)
                    enum_list.append({"value": val[0], "desc": desc})
            if enum_list:
                plugin_data.enum_map[int(dps)] = enum_list

    def _get_localized_desc(self, desc_dict: dict, locale: str) -> str:
        """根据 locale 从多语言描述字典中选取对应描述。

        按以下优先级匹配：
        1. 精确 locale 匹配（如 "zh-Hans"、"de"）
        2. 特殊别名映射（如 "zh-Hant" → "zh-TW"）
        3. 语言前缀匹配（如 "es-LA" → "es"）
        4. 英语回退
        5. 任意可用值

        Args:
            desc_dict: 多语言描述字典 {"zh-Hans": "待机中", "en": "Standing by...", ...}
            locale: 目标语言代码

        Returns:
            对应语言的描述字符串，无匹配时返回空字符串
        """
        if not desc_dict:
            return ""

        # 构建候选语言列表（按优先级）
        candidates = [locale]
        lang_prefix = locale.split("-")[0]

        # 特殊别名映射
        if locale == "zh-Hant":
            candidates.extend(["zh-TW", "zh-Hant", "zh-Hans", "zh"])
        elif lang_prefix == "zh":
            candidates.extend(["zh-Hans", "zh-Hant", "zh-TW", "zh"])
        elif locale == "es-LA":
            candidates.extend(["es", "es-LA"])
        else:
            candidates.append(lang_prefix)

        # 英语作为通用回退
        candidates.append("en")

        for key in candidates:
            if key in desc_dict and desc_dict[key]:
                return desc_dict[key]

        # 任何可用值
        for v in desc_dict.values():
            if v:
                return v
        return ""

    async def _async_load_cache(self, plugin_hash: str, bundle_path: str) -> Optional[PluginData]:
        """从 HA Store 加载插件缓存。

        检查缓存是否存在且 Bundle MD5 匹配。

        Args:
            plugin_hash: 插件 hash
            bundle_path: Bundle 文件路径

        Returns:
            PluginData 实例（缓存有效时），None（缓存无效时）
        """
        from ..const import STORAGE_PLUGIN_PREFIX
        from homeassistant.helpers.storage import Store

        store = Store(self._hass, 1, f"{STORAGE_PLUGIN_PREFIX}{plugin_hash}")
        cached = await store.async_load()
        if not cached:
            return None

        # 检查 Bundle MD5 是否匹配（文件 I/O 放到 executor 中执行）
        def _compute_bundle_md5():
            with open(bundle_path, "rb") as f:
                return hashlib.md5(f.read()).hexdigest()

        try:
            current_md5 = await self._hass.async_add_executor_job(_compute_bundle_md5)
        except Exception:
            return None

        if cached.get("bundle_md5") != current_md5:
            _LOGGER.info("Bundle MD5 不匹配，重新解析: %s", plugin_hash)
            return None

        # 从缓存恢复 PluginData
        plugin_data = PluginData(plugin_hash=plugin_hash, bundle_path=bundle_path)
        plugin_data.bundle_md5 = current_md5
        plugin_data.dp_programs = cached.get("dp_programs", {})
        plugin_data.dp_status = cached.get("dp_status", {})
        plugin_data.dp_mode = cached.get("dp_mode", {})
        plugin_data.dp_temperature = cached.get("dp_temperature", {})
        plugin_data.dp_rinse = cached.get("dp_rinse", {})
        plugin_data.dp_spin = cached.get("dp_spin", {})
        plugin_data.dp_drying_mode = cached.get("dp_drying_mode", {})
        plugin_data.dp_soak = cached.get("dp_soak", {})
        plugin_data.dp_dry_and_care = cached.get("dp_dry_and_care", {})
        plugin_data.dp_dry_method = cached.get("dp_dry_method", {})
        plugin_data.dp_steam = cached.get("dp_steam", {})
        plugin_data.dpm_methods = cached.get("dpm_methods", [])
        plugin_data.dpm_cache_fields = cached.get("dpm_cache_fields", [])
        plugin_data.device_errors = {
            int(k): v for k, v in cached.get("device_errors", {}).items()
        }
        plugin_data.dryer_start_errors = {
            int(k): v for k, v in cached.get("dryer_start_errors", {}).items()
        }
        plugin_data.enum_map = {
            int(k): v for k, v in cached.get("enum_map", {}).items()
        }
        plugin_data.product_models = cached.get("product_models", {})
        plugin_data.locale = cached.get("locale", "zh-Hans")
        plugin_data.api_level = cached.get("api_level", 0)
        plugin_data.plugin_type = cached.get("plugin_type", "")
        plugin_data.rotation_speed = cached.get("rotation_speed", {})
        plugin_data.dp_spin_display_map = {
            int(k): v for k, v in cached.get("dp_spin_display_map", {}).items()
        }
        return plugin_data

    async def _async_save_cache(self, plugin_data: PluginData):
        """保存插件解析结果到 HA Store。

        Args:
            plugin_data: PluginData 实例
        """
        from ..const import STORAGE_PLUGIN_PREFIX
        from homeassistant.helpers.storage import Store

        store = Store(self._hass, 1, f"{STORAGE_PLUGIN_PREFIX}{plugin_data.hash}")
        await store.async_save({
            "bundle_md5": plugin_data.bundle_md5,
            "locale": plugin_data.locale,
            "api_level": plugin_data.api_level,
            "plugin_type": plugin_data.plugin_type,
            "dp_programs": plugin_data.dp_programs,
            "dp_status": plugin_data.dp_status,
            "dp_mode": plugin_data.dp_mode,
            "dp_temperature": plugin_data.dp_temperature,
            "dp_rinse": plugin_data.dp_rinse,
            "dp_spin": plugin_data.dp_spin,
            "dp_drying_mode": plugin_data.dp_drying_mode,
            "dp_soak": plugin_data.dp_soak,
            "dp_dry_and_care": plugin_data.dp_dry_and_care,
            "dp_dry_method": plugin_data.dp_dry_method,
            "dp_steam": plugin_data.dp_steam,
            "dpm_methods": plugin_data.dpm_methods,
            "dpm_cache_fields": plugin_data.dpm_cache_fields,
            "device_errors": {str(k): v for k, v in plugin_data.device_errors.items()},
            "dryer_start_errors": {str(k): v for k, v in plugin_data.dryer_start_errors.items()},
            "enum_map": {str(k): v for k, v in plugin_data.enum_map.items()},
            "product_models": plugin_data.product_models,
            "rotation_speed": plugin_data.rotation_speed,
            "dp_spin_display_map": {str(k): v for k, v in plugin_data.dp_spin_display_map.items()},
        })

    async def async_load_all_plugins(self, locale: str = "zh-Hans") -> dict:
        """扫描插件目录，加载所有可用插件。

        Returns:
            {plugin_hash: PluginData} 字典
        """
        plugin_dirs = await self._hass.async_add_executor_job(
            self._find_plugin_dirs
        )
        for plugin_dir in plugin_dirs:
            try:
                plugin_data = await self.async_load_plugin(plugin_dir, locale)
                if plugin_data:
                    self._plugins[plugin_data.hash] = plugin_data
            except Exception as e:
                _LOGGER.error("加载插件失败 %s: %s", plugin_dir, e)

        _LOGGER.info("已加载 %d 个插件", len(self._plugins))
        return self._plugins

    def _find_plugin_dirs(self) -> List[str]:
        """查找所有插件目录。

        搜索集成目录下的 plugins 文件夹。

        Returns:
            插件目录路径列表
        """
        result = []
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        search_dirs = [
            os.path.join(base_dir, "plugins"),
            os.path.join(base_dir, "..", "plugins"),
        ]

        for search_dir in search_dirs:
            search_dir = os.path.normpath(search_dir)
            if not os.path.isdir(search_dir):
                continue
            for entry in os.listdir(search_dir):
                plugin_path = os.path.join(search_dir, entry)
                if os.path.isdir(plugin_path) and os.path.isfile(
                    os.path.join(plugin_path, "index.ios.bundle")
                ):
                    result.append(plugin_path)

        return result

    def get_plugin_strict(self, product_id: str) -> Optional[PluginData]:
        """严格匹配插件（不回退）。

        匹配优先级：
        1. 精确映射 (_product_map)
        2. publishConfig model 匹配（从 Bundle 提取的产品型号表）
        3. 产品类别匹配（roborock.wm.* / wm / washer / washing）

        Args:
            product_id: 设备标识，可能是 model（如 "roborock.wm.a114"）、
                        category（如 "roborock.wm"）或 UUID

        Returns:
            PluginData 实例，无匹配时返回 None
        """
        if not product_id or not self._plugins:
            return None

        pid_lower = product_id.lower()

        # 第一优先级：精确映射
        if product_id in self._product_map:
            _LOGGER.debug("设备 %s 精确匹配插件: %s", product_id, self._product_map[product_id])
            return self._plugins.get(self._product_map[product_id])

        # 第二优先级：publishConfig model 匹配
        # 从 "roborock.wm.a114" 提取 "a114"，在 Bundle 的 publishConfig 中查找
        model_match = re.search(r'\.([a-z]+\d+)$', pid_lower)
        if model_match:
            model_code = model_match.group(1)
            for plugin_hash, plugin in self._plugins.items():
                if model_code in plugin.product_models:
                    info = plugin.product_models[model_code]
                    _LOGGER.info(
                        "设备 %s 通过 publishConfig 匹配: model=%s, alias=%s, target=%s",
                        product_id, model_code, info.get("alias"), info.get("target"),
                    )
                    return plugin

        # 第三优先级：产品类别匹配
        # 支持: roborock.wm.*, .wm., wm, washer, washing
        category_patterns = ["roborock.wm.", ".wm.", "wm", "washer", "washing"]
        if any(p in pid_lower for p in category_patterns):
            for plugin_hash, plugin in self._plugins.items():
                _LOGGER.info("设备 %s 类别匹配插件: %s", product_id, plugin_hash)
                return plugin

        return None

    def get_plugin_for_device(self, product_id: str) -> Optional[PluginData]:
        """根据设备 productId 获取对应插件。

        优先级：
        1. 已映射的 product_id → plugin
        2. 按产品类别匹配（roborock.wm.* / wm / washer / washing → 洗衣机插件）
        3. 回退到第一个可用插件

        Args:
            product_id: 设备的 productId，可能是 UUID 格式（如 "67VAmq..."）
                        或模型格式（如 "roborock.wm.a114"）或类别（如 "wm"）

        Returns:
            PluginData 实例，无匹配时返回 None
        """
        if not product_id:
            # product_id 为空时直接回退
            if self._plugins:
                fallback = next(iter(self._plugins.values()))
                _LOGGER.info("设备 product_id 为空，回退到插件: %s", fallback.hash)
                return fallback
            return None

        pid_lower = product_id.lower()

        # 第一优先级：精确映射
        if product_id in self._product_map:
            _LOGGER.debug("设备 %s 精确匹配插件: %s", product_id, self._product_map[product_id])
            return self._plugins.get(self._product_map[product_id])

        # 第二优先级：产品类别匹配
        # 支持: roborock.wm.*, .wm., wm, washer, washing
        category_patterns = ["roborock.wm.", ".wm.", "wm", "washer", "washing"]
        is_washer = any(p in pid_lower for p in category_patterns)

        if is_washer:
            for plugin_hash, plugin in self._plugins.items():
                _LOGGER.info("设备 %s 类别匹配插件: %s", product_id, plugin_hash)
                return plugin

        # 第三优先级：回退到第一个可用插件
        if self._plugins:
            fallback = next(iter(self._plugins.values()))
            _LOGGER.info(
                "设备 %s 无精确/类别匹配，回退到插件: %s（当前仅有一个插件，回退匹配）",
                product_id, fallback.hash,
            )
            return fallback

        _LOGGER.warning("设备 %s 无可用插件", product_id)
        return None
