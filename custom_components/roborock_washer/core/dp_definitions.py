# -*- coding: utf-8 -*-
"""石头洗衣机 HomeAssistant 集成 - DP 定义回退模块。

本模块从 `js_modules/dp_definitions.js` 移植为 Python 常量，
作为插件 Bundle 不可用时的回退定义。包含了洗衣机所有 DP ID
和枚举值的静态定义。

数据来源：index.ios.bundle 模块 724（行 781）还原，
设备：com.roborock.washer (Roborock 洗衣机)。
"""


class WasherDP:
    """洗衣机 DP ID 定义。

    每个 DP 是一个数据点，通过 {dp_id: value} 格式与设备通信。
    """

    START = "200"                      # 启动/停止 (1=启动, 0=停止)
    PAUSE = "201"                      # 暂停 (1=暂停)
    SHUTDOWN = "202"                   # 关机 (1=关机)
    STATUS = "203"                     # 设备状态 (只读, 见 DPStatus)
    MODE = "204"                       # 洗涤模式 (见 DPMode)
    PROGRAM = "205"                    # 洗涤程序 (见 DPProgram)
    CHILD_LOCK = "206"                 # 童锁
    TEMPERATURE = "207"               # 水温 (见 DPTemperature)
    RINSE = "208"                      # 漂洗次数 (见 DPRinse)
    SPIN = "209"                       # 转速 (见 DPSpin)
    DRYING_MODE = "210"               # 烘干模式 (见 DPDryingMode)
    AUTO_DETERGENT = "211"            # 自动投放洗涤剂
    AUTO_SOFTENER = "212"             # 自动投放柔顺剂
    DETERGENT_TYPE = "213"            # 洗涤剂类型
    SOFTENER_TYPE = "214"             # 柔顺剂类型
    DIRT_DETECTION_SWITCH = "215"     # 脏污检测开关
    DIRT_DETECTION_STATUS = "216"     # 脏污检测状态
    PRESET = "217"                    # 预约时间 (分钟)
    TIME_LEFT = "218"                 # 剩余时间 (分钟, 只读)
    DOOR_LOCK = "219"                 # 门锁状态 (只读)
    ERROR = "220"                     # 错误码 (只读)
    SAVE_CLOUD_PROGRAM = "221"        # 保存云端自定义程序
    LOAD_CLOUD_PROGRAM = "222"        # 加载自定义程序 (位域编码)
    SOUND = "223"                     # 提示音
    SELF_CLEAN_TIMES = "224"          # 桶自洁次数
    CACHE_WASHING_PREFERENCE = "225"  # 缓存洗涤偏好
    IS_DETERGENT_EMPTY = "226"        # 洗涤剂是否用完
    IS_SOFTENER_EMPTY = "227"         # 柔顺剂是否用完
    UV_LIGHT = "228"                  # UV 杀菌灯
    IS_REMOTE_CONTROL_AUTHORIZED = "232"  # 远程控制授权
    SOAK = "233"                      # 浸泡 (见 DPSoak)
    TOTAL_TIME = "234"                # 总时间 (分钟)
    SMART_HOSTING = "235"             # 智能托管
    SMART_HOSTING_TIME = "236"        # 智能托管时间
    FEATURE_BITS = "237"              # 功能位图 (只读)
    SMART_HOSTING_WAITED_TIME = "238" # 智能托管等待时间
    CUSTOM_PROGRAM_CLEANING_TIME = "239"  # 自定义程序清洗时间
    SILENT_MODE_ON = "240"            # 静音模式开关
    SILENT_MODE_START_TIME = "241"    # 静音开始时间 (分钟从午夜)
    SILENT_MODE_END_TIME = "242"      # 静音结束时间
    DRY_CARE_MODE = "244"             # 烘干护理模式 (见 DPDryAndCare)
    SOFTENER_EXPANSION_TYPE = "245"   # 柔顺剂扩展类型
    SMILE_LIGHT_STATUS = "247"        # 微笑灯状态
    DETERGENT_EXPANSION_TYPE = "248"  # 洗涤剂扩展类型
    FLUFF_CLEANED = "249"             # 绒毛清理完成
    IS_NEED_FLUFF_CLEAN = "250"       # 需要清理绒毛
    POWER_LIGHT = "251"               # 电源指示灯
    PANEL_PROGRAM_PARAMS_SET = "252"  # 面板程序参数设置
    PANEL_PROGRAM_PARAMS_SET_RESULT = "253"  # 面板程序参数设置结果
    SAVE_ADAPTED_CLOUD_PROGRAM = "254"  # 保存适配云端程序
    WASH_DRY_LINKED = "255"           # 洗烘联动
    DRYING_METHOD = "256"             # 烘干方法 (见 DPDryMethod)
    STEAM_VOLUME = "257"              # 蒸汽量 (见 DPSteam)
    ION_DEODORIZATION = "258"         # 离子除味
    PANEL_TIMING_PROGRAM_PARAMS = "260"  # 面板定时程序参数
    STEAM_CARE_TIME = "261"           # 蒸汽护理次数
    DEVICE_BOUND = "262"              # 设备绑定状态
    CLOTH_PUT_IN = "263"              # 衣物放入状态
    CLOTH_READY_TO_DRY_COUNT_DOWN = "264"  # 衣物准备烘干倒计时
    START_DRYER_ERROR = "265"         # 启动烘干错误
    WIFI_LINKAGE_RESET = "266"        # WiFi 联动重置


class DPStatus:
    """设备状态枚举 (DP 203)。"""

    STANDBY = 1               # 待机
    CHECKING = 2              # 检测中
    SOAKING = 3               # 浸泡中
    WASHING = 4               # 洗涤中
    RINSING = 5               # 漂洗中
    DEWATERING = 6            # 脱水中
    DRYING = 7                # 烘干中
    COOLING = 8               # 冷却中
    APPOINTMENT = 9           # 预约中
    COMPLETE = 10             # 完成
    UPDATING = 11             # 更新中
    SMART_HOSTING = 12        # 智能托管
    SMART_HOSTING_WAITING = 13  # 智能托管等待
    STEAM_CARING = 14         # 蒸汽护理中
    DESCALING = 15            # 除垢中
    CLOTH_READY = 16          # 衣物就绪
    WAITING_FOR_DRYING = 17   # 等待烘干
    PRE_HEATING = 18          # 预热中
    PRE_HEAT_COMPLETE = 19    # 预热完成
    IN_CARE = 20              # 护理中

    # 状态中文名称映射
    NAMES = {
        1: "待机中", 2: "检测中", 3: "浸泡中", 4: "洗涤中",
        5: "漂洗中", 6: "脱水中", 7: "烘干中", 8: "冷却中",
        9: "预约中", 10: "完成", 11: "更新中", 12: "智能托管",
        13: "智能托管等待", 14: "蒸汽护理中", 15: "除垢中",
        16: "衣物就绪", 17: "等待烘干", 18: "预热中",
        19: "预热完成", 20: "护理中",
    }


class DPMode:
    """洗涤模式枚举 (DP 204)。"""

    WASH = 1       # 洗涤
    WASH_AND_DRY = 2  # 洗烘
    DRY = 3        # 烘干
    TREATMENT = 4  # 护理

    NAMES = {1: "洗涤", 2: "洗烘", 3: "烘干", 4: "护理"}


class DPProgram:
    """洗涤程序枚举 (DP 205, 共 58 种)。"""

    MIXED = 1               # 混合洗
    QUICK = 2               # 快洗
    STERILIZATION = 3       # 除菌
    WOOL = 4                # 羊毛
    AIR = 5                 # 空气洗
    CLOUD_PROGRAM = 6       # 自定义程序
    HOME_TEXTILE = 7        # 家纺
    DOWN = 8                # 羽绒
    SILK = 9                # 真丝
    RINSE_AND_DEHYDRATE = 10  # 漂洗+脱水
    DEHYDRATE = 11          # 单脱水
    SELF_CLEAN = 12         # 桶自洁
    BABY = 13               # 婴儿洗
    MITES_REMOVAL = 14      # 除螨
    SPORTS = 15             # 运动
    NIGHT = 16              # 夜间洗
    NEW = 17                # 新衣洗
    SHIRT = 18              # 衬衫
    CHEMICAL_FIBER = 19     # 化纤
    UNDERWEAR = 20          # 内衣
    SOFT = 21               # 柔洗
    STRONG = 22             # 强力洗
    COTTON_OR_LINEN = 23    # 棉麻
    SEASON = 24             # 换季洗
    WARM = 25               # 温水洗
    BRA = 26                # 文胸
    UNDERPANTS = 27         # 内裤
    BOILING = 28            # 煮洗
    SOAKING = 29            # 浸泡洗
    SOCKS = 30              # 袜子
    TOWEL = 31              # 毛巾
    MITES_REMOVAL_2 = 32    # 除螨2
    ECO = 33                # 节能洗
    TWENTY_DEGREES = 34     # 20度洗
    T_SHIRT = 35            # T恤
    DIRT = 36               # 脏污洗
    SMALL_THINGS = 37       # 小件洗
    MIXING = 39             # 混合洗2
    BATH_TOWEL = 40         # 浴巾
    JEANS = 41              # 牛仔
    OUTDOORS = 42           # 户外
    TIMED_DRYING = 43       # 定时烘干
    OUTDOOR_JACKETS = 44    # 冲锋衣
    YOGA = 45               # 瑜伽
    QUILT_DRYING = 46       # 被子烘干
    FLAX = 47               # 亚麻
    SUIT = 48               # 西装
    SPORT_SHOES = 49        # 运动鞋
    RACK_DRYING = 50        # 支架烘干
    SUMMER_QUILT = 51       # 夏凉被
    WIND_BREAKER = 52       # 风衣
    STEAM_CARE = 53         # 蒸汽护理
    DESCALING = 54          # 除垢
    DEEP_SELF_CLEAN = 55    # 深度桶自洁
    PET_CARE = 56           # 宠物护理
    SMALL_THINGS_DRYING = 57  # 小件烘干

    NAMES = {
        1: "混合洗", 2: "快洗", 3: "除菌", 4: "羊毛", 5: "空气洗",
        6: "自定义程序", 7: "家纺", 8: "羽绒", 9: "真丝",
        10: "漂洗+脱水", 11: "单脱水", 12: "桶自洁", 13: "婴儿洗",
        14: "除螨", 15: "运动", 16: "夜间洗", 17: "新衣洗",
        18: "衬衫", 19: "化纤", 20: "内衣", 21: "柔洗",
        22: "强力洗", 23: "棉麻", 24: "换季洗", 25: "温水洗",
        26: "文胸", 27: "内裤", 28: "煮洗", 29: "浸泡洗",
        30: "袜子", 31: "毛巾", 32: "除螨2", 33: "节能洗",
        34: "20度洗", 35: "T恤", 36: "脏污洗", 37: "小件洗",
        39: "混合洗2", 40: "浴巾", 41: "牛仔", 42: "户外",
        43: "定时烘干", 44: "冲锋衣", 45: "瑜伽", 46: "被子烘干",
        47: "亚麻", 48: "西装", 49: "运动鞋", 50: "支架烘干",
        51: "夏凉被", 52: "风衣", 53: "蒸汽护理", 54: "除垢",
        55: "深度桶自洁", 56: "宠物护理", 57: "小件烘干",
    }


class DPTemperature:
    """水温枚举 (DP 207)。"""

    L1 = 1  # 冷水/常温
    L2 = 2  # 低温
    L3 = 3  # 中温
    L4 = 4  # 高温
    L5 = 5  # 最高
    L6 = 6  # 20度
    L7 = 7  # 超高温

    NAMES = {1: "冷水", 2: "低温", 3: "中温", 4: "高温", 5: "最高", 6: "20度", 7: "超高温"}


class DPRinse:
    """漂洗次数枚举 (DP 208)。"""

    L0 = 0  # 无漂洗
    L1 = 1  # 1次
    L2 = 2  # 2次
    L3 = 3  # 3次
    L4 = 4  # 4次
    L5 = 5  # 5次

    NAMES = {0: "无漂洗", 1: "1次", 2: "2次", 3: "3次", 4: "4次", 5: "5次"}


class DPSpin:
    """转速枚举 (DP 209)。"""

    L1 = 1
    L2 = 2
    L3 = 3
    L4 = 4
    L5 = 5
    L6 = 6
    L7 = 7

    NAMES = {1: "无脱水", 2: "400 RPM", 3: "600 RPM", 4: "800 RPM", 5: "1000 RPM", 6: "1200 RPM", 7: "1400 RPM"}


class DPDryingMode:
    """烘干模式枚举 (DP 210)。"""

    NONE = 0   # 无
    QUICK = 1  # 快速
    IRON = 2   # 熨烫
    STORE = 3  # 储藏

    NAMES = {0: "无", 1: "快速", 2: "熨烫", 3: "储藏"}


class DPSoak:
    """浸泡枚举 (DP 233)。"""

    L0 = 0  # 无浸泡
    L1 = 1  # 低
    L2 = 2  # 中
    L3 = 3  # 高
    L4 = 4  # 最长
    L5 = 5  # 30分钟

    NAMES = {0: "无浸泡", 1: "低", 2: "中", 3: "高", 4: "最长", 5: "30分钟"}


class DPDryAndCare:
    """烘干护理枚举 (DP 244)。"""

    SOFT = 1    # 柔软
    NORMAL = 2  # 标准

    NAMES = {1: "柔软", 2: "标准"}


class DPDryMethod:
    """烘干方法枚举 (DP 256)。"""

    L1 = 1
    L2 = 2
    L3 = 3

    NAMES = {1: "方法1", 2: "方法2", 3: "方法3"}


class DPSteam:
    """蒸汽量枚举 (DP 257)。"""

    L0 = 0  # 无
    L1 = 1
    L2 = 2
    L3 = 3
    L4 = 4

    NAMES = {0: "无", 1: "低", 2: "中", 3: "高", 4: "最高"}


class DPBoolean:
    """布尔值定义。"""

    TRUE = 1
    FALSE = 0


# ==================== DP → HA 平台映射规则 ====================

# 定义哪些 DP 映射到哪种 HA 平台，以及枚举来源
# 格式: {dp_id: {"name": str, "platform": str, "icon": str, "enum": class|None}}
DP_PLATFORM_MAP = {
    WasherDP.STATUS: {
        "name": "设备状态",
        "platform": "sensor",
        "icon": "mdi:washing-machine",
        "enum": DPStatus,
    },
    WasherDP.MODE: {
        "name": "洗涤模式",
        "platform": "select",
        "icon": "mdi:tune",
        "enum": DPMode,
    },
    WasherDP.PROGRAM: {
        "name": "洗涤程序",
        "platform": "select",
        "icon": "mdi:format-list-bulleted",
        "enum": DPProgram,
    },
    WasherDP.CHILD_LOCK: {
        "name": "童锁",
        "platform": "switch",
        "icon": "mdi:lock",
        "enum": None,
    },
    WasherDP.TEMPERATURE: {
        "name": "水温",
        "platform": "select",
        "icon": "mdi:thermometer",
        "enum": DPTemperature,
    },
    WasherDP.RINSE: {
        "name": "漂洗次数",
        "platform": "select",
        "icon": "mdi:water",
        "enum": DPRinse,
    },
    WasherDP.SPIN: {
        "name": "转速",
        "platform": "select",
        "icon": "mdi:rotate-3d",
        "enum": DPSpin,
    },
    WasherDP.DRYING_MODE: {
        "name": "烘干模式",
        "platform": "select",
        "icon": "mdi:tumble-dryer",
        "enum": DPDryingMode,
    },
    WasherDP.AUTO_DETERGENT: {
        "name": "自动投放洗涤剂",
        "platform": "switch",
        "icon": "mdi:chemical-weapon",
        "enum": None,
    },
    WasherDP.AUTO_SOFTENER: {
        "name": "自动投放柔顺剂",
        "platform": "switch",
        "icon": "mdi:flower",
        "enum": None,
    },
    WasherDP.PRESET: {
        "name": "预约时间",
        "platform": "number",
        "icon": "mdi:clock-outline",
        "enum": None,
        "min": 0,
        "max": 1440,
        "unit": "min",
    },
    WasherDP.TIME_LEFT: {
        "name": "剩余时间",
        "platform": "sensor",
        "icon": "mdi:timer-sand",
        "enum": None,
        "unit": "min",
    },
    WasherDP.DOOR_LOCK: {
        "name": "门锁状态",
        "platform": "sensor",
        "icon": "mdi:door",
        "enum": None,
    },
    WasherDP.ERROR: {
        "name": "错误码",
        "platform": "sensor",
        "icon": "mdi:alert-circle",
        "enum": None,
    },
    WasherDP.START_DRYER_ERROR: {
        "name": "洗烘联动启动错误",
        "platform": "sensor",
        "icon": "mdi:link-off",
        "enum": None,
    },
    WasherDP.SOUND: {
        "name": "提示音",
        "platform": "switch",
        "icon": "mdi:volume-high",
        "enum": None,
    },
    WasherDP.UV_LIGHT: {
        "name": "UV 杀菌灯",
        "platform": "switch",
        "icon": "mdi:lightbulb-variant",
        "enum": None,
    },
    WasherDP.SOAK: {
        "name": "浸泡",
        "platform": "select",
        "icon": "mdi:water-opacity",
        "enum": DPSoak,
    },
    WasherDP.SILENT_MODE_ON: {
        "name": "静音模式",
        "platform": "switch",
        "icon": "mdi:volume-off",
        "enum": None,
    },
    WasherDP.WASH_DRY_LINKED: {
        "name": "洗烘联动",
        "platform": "switch",
        "icon": "mdi:link",
        "enum": None,
    },
    WasherDP.ION_DEODORIZATION: {
        "name": "离子除味",
        "platform": "switch",
        "icon": "mdi:air-filter",
        "enum": None,
    },
    WasherDP.DRY_CARE_MODE: {
        "name": "烘干护理",
        "platform": "select",
        "icon": "mdi:tumble-dryer",
        "enum": DPDryAndCare,
    },
    WasherDP.DRYING_METHOD: {
        "name": "烘干方法",
        "platform": "select",
        "icon": "mdi:tumble-dryer",
        "enum": DPDryMethod,
    },
    WasherDP.STEAM_VOLUME: {
        "name": "蒸汽量",
        "platform": "select",
        "icon": "mdi:water-steam",
        "enum": DPSteam,
    },
}


# ==================== 内置错误码定义（回退用） ====================

# 当插件 Bundle 不可用时使用此静态定义
FALLBACK_DEVICE_ERRORS = {
    1: {"title": "进水异常(E1)", "detail": "确认供水是否正常，排查后按启动/暂停键继续运行程序"},
    2: {"title": "排水异常(E2)", "detail": "检查排水管状态"},
    3: {"title": "门锁异常(E3)", "detail": "检查并重新关好机门"},
    4: {"title": "筒内水位感知异常(E4)", "detail": "长按电源关机后重新运行排水程序"},
    5: {"title": "DD电机变频板异常(E5)", "detail": "受电网电压波动等因素影响"},
    6: {"title": "水加热器异常(E6)", "detail": "长按电源关机后重新运行程序"},
    7: {"title": "筒内水温感知异常(E7)", "detail": "温度传感器错误"},
    10: {"title": "通讯异常(E10)", "detail": "受用电环境电磁干扰等因素影响"},
    11: {"title": "传感器感知温度异常(E11)", "detail": "长按电源关机后选择单烘干模式重试"},
    12: {"title": "传感器感知温度异常(E12)", "detail": "长按电源关机后选择单烘干模式重试"},
    13: {"title": "传感器感知温度异常(E13)", "detail": "长按电源关机后选择单烘干模式重试"},
    14: {"title": "传感器感知温度异常(E14)", "detail": "长按电源关机后选择单烘干模式重试"},
    15: {"title": "烘干加热器异常(E15)", "detail": "长按电源关机后选择单烘干模式重试"},
    16: {"title": "风机转速异常(E16)", "detail": "受电网电压波动等因素影响"},
    17: {"title": "烘干温度保护(E17)", "detail": "受电网电压波动等因素影响"},
    18: {"title": "风机转速异常(E18)", "detail": "受电网电压波动等因素影响"},
    19: {"title": "衣物偏心大(Unb)", "detail": "检查运输螺栓是否拆除、地面是否平整、衣物分布"},
    20: {"title": "蒸汽模块缺水", "detail": "蒸汽模块的水箱水量不足"},
    21: {"title": "蒸汽模块异常(E21)", "detail": "长按电源关机后重新选择蒸汽护理程序"},
    22: {"title": "传感器感知温度异常(干衣机)", "detail": "长按电源关机后重新选择烘干模式"},
    23: {"title": "传感器感知温度异常(干衣机E61)", "detail": "长按电源关机后重新选择烘干模式"},
    24: {"title": "传感器感知温度异常(干衣机E62)", "detail": "长按电源关机后重新选择烘干模式"},
    25: {"title": "传感器感知温度异常(干衣机E63)", "detail": "长按电源关机后重新选择烘干模式"},
    26: {"title": "传感器感知温度异常(干衣机E64)", "detail": "长按电源关机后重新选择烘干模式"},
    27: {"title": "风机转速异常(干衣机E16)", "detail": "断电30秒后重新通电运行程序"},
    28: {"title": "电机变频板异常(干衣机E5)", "detail": "断电30秒后重新通电运行程序"},
    29: {"title": "烘干温度保护(干衣机E65)", "detail": "长按电源关机后重新选择烘干模式"},
    30: {"title": "水箱满错误(干衣机FUL)", "detail": "取出水箱倒水后继续运行程序"},
}

# ==================== startWith 可选参数（回退定义） ====================

# DPM.cache 字段名 → DP ID 映射 (从 bundle 逆向提取)
# 插件的 dpm_cache_fields 提取的是字段名（如 "temperature"），
# 通过此映射转换为 DP ID（如 "207"）
# 插件可用时优先使用插件的 dpm_cache_fields，插件不可用时使用此完整列表
DPM_CACHE_FIELD_TO_DP = {
    "soak": "233",            # 浸泡
    "temperature": "207",     # 水温
    "rinse": "208",           # 漂洗次数
    "spin": "209",            # 转速
    "dryingMode": "210",      # 烘干模式
    "dryCareMode": "244",     # 烘干护理
    "autoDetergent": "211",   # 自动投放洗涤剂
    "autoSoftener": "212",    # 自动投放柔顺剂
    "dryingMethod": "256",    # 烘干方式
    "steamVolume": "257",     # 蒸汽量
    "washDryLinked": "255",   # 洗烘联动
    "ionDeodorization": "258", # 离子除味
}

# startWith 可选参数 DP ID 列表（当插件不可用时的回退）
FALLBACK_START_OPTIONAL_DPS = list(DPM_CACHE_FIELD_TO_DP.values())


def get_start_optional_dps(plugin_data=None) -> list:
    """获取 startWith 可选参数 DP ID 列表。

    优先从插件的 dpm_cache_fields 获取（通过字段名→DP ID 映射转换），
    插件不可用或字段为空时回退到内置完整列表。

    Args:
        plugin_data: PluginData 实例，可为 None

    Returns:
        DP ID 字符串列表
    """
    if plugin_data and plugin_data.dpm_cache_fields:
        dps = []
        for field_name in plugin_data.dpm_cache_fields:
            dp_id = DPM_CACHE_FIELD_TO_DP.get(field_name)
            if dp_id and dp_id not in dps:
                dps.append(dp_id)
        if dps:
            return dps
    return FALLBACK_START_OPTIONAL_DPS


# ==================== 布尔型 DP 集合（回退定义） ====================

# 从 DP_PLATFORM_MAP 中提取所有 switch 平台的 DP ID
# 用于 helpers.py 判断 DP 是否为布尔型
def _extract_switch_dps() -> set:
    """从 DP_PLATFORM_MAP 提取 switch 类型的 DP ID 集合。"""
    return {
        dp_id for dp_id, config in DP_PLATFORM_MAP.items()
        if config.get("platform") == "switch"
    }


FALLBACK_SWITCH_DPS = _extract_switch_dps()


# 洗烘联动启动错误码（DP 265）回退定义
FALLBACK_DRYER_START_ERRORS = {
    1: {"title": "洗烘联动无法启动：干衣机在运行中"},
    2: {"title": "洗烘联动无法启动：干衣机处于报错状态"},
    3: {"title": "洗烘联动无法启动：干衣机烘干完成请先取衣"},
    4: {"title": "洗烘联动无法启动：干衣机等待托管中"},
    5: {"title": "洗烘联动无法启动：干衣机智能托管中"},
    6: {"title": "洗烘联动无法启动：干衣机预约倒计时中"},
    7: {"title": "洗烘联动启动失败：请检查干衣机网络连接"},
}
