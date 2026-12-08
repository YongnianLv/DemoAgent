# -*- coding: utf-8 -*-
"""
配置模块 — 从 .env 加载全部配置，提供安全的类型转换。
参考并优化自 YL 项目的 config.py（去重、补全、增加新模块配置）。
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# 兼容 PyInstaller 打包：exe 运行时以可执行文件所在目录为基准
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# ---------- 基础 ----------
APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
APP_PORT = int(os.getenv("APP_PORT", "8777"))
APP_DEBUG = os.getenv("APP_DEBUG", "false").lower() in ("1", "true", "yes", "on")
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# ---------- HTTP 策略（统一超时/重试） ----------
HTTP_CONNECT_TIMEOUT = float(os.getenv("HTTP_CONNECT_TIMEOUT", "5"))
HTTP_READ_TIMEOUT = float(os.getenv("HTTP_READ_TIMEOUT", "12"))
HTTP_RETRIES = int(os.getenv("HTTP_RETRIES", "2"))
HTTP_BACKOFF_FACTOR = float(os.getenv("HTTP_BACKOFF_FACTOR", "0.5"))
HTTP_NO_PROXY = os.getenv("HTTP_NO_PROXY", "true").lower() in ("1", "true", "yes", "on")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# ---------- 大模型（火山方舟 / OpenAI 兼容） ----------
# 兼容 YL 项目的 ARK_API_KEY / ARK_MODEL 命名
LLM_API_KEY = os.getenv("ARK_API_KEY", "") or os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3"))
LLM_MODEL = os.getenv("ARK_MODEL", os.getenv("LLM_MODEL", "doubao-1-5-pro-32k-250115"))
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "60"))
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.7"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "1500"))

# 备选模型链（逗号分隔，按顺序尝试）。
# 背景：2026-11-10 线上主模型 `deepseek-v4.1-flash` 免费额度耗尽，所有请求 403，
# 研判/对话静默降级成规则回答 —— 但账号里其实还有多个可用模型。
# 现在主模型失败会自动切换，只在全链失败时才降级。
# 实测（2026-11-10，百炼兼容模式）：
#   deepseek-v4.1-flash-1017  4.8s / 480字  ← 当前主模型
#   deepseek-v4-flash-0731    9.4s / 392字
#   qwen3.8-flash            17.5s / 238字
#   qwen3.8-max-0902         19.9s / 275字
LLM_FALLBACK_MODELS = [
    m.strip()
    for m in os.getenv(
        "LLM_FALLBACK_MODELS",
        "deepseek-v4-flash-0731,qwen3.8-flash,qwen3.8-max-0902",
    ).split(",")
    if m.strip()
]
# 单次请求最多尝试几个模型（避免主链路全挂时把页面拖到 3 分钟）
LLM_MAX_ATTEMPTS = int(os.getenv("LLM_MAX_ATTEMPTS", "3"))

# ---------- 缓存 ----------
ETF_CACHE_TTL = int(os.getenv("ETF_CACHE_TTL", "30"))       # ETF 列表缓存（秒）
QUOTE_CACHE_TTL = int(os.getenv("QUOTE_CACHE_TTL", "15"))   # 行情缓存（秒）
NEWS_CACHE_TTL = int(os.getenv("NEWS_CACHE_TTL", "180"))    # 新闻缓存（秒）

# ---------- ETF ----------
ETF_TOP_N = int(os.getenv("ETF_TOP_N", "300"))              # 默认加载 ETF 数量

# ---------- 新闻源 ----------
CLS_ENABLED = os.getenv("CLS_ENABLED", "true").lower() in ("1", "true", "yes", "on")
CLS_TELEGRAPH_URL = os.getenv("CLS_TELEGRAPH_URL", "https://www.cls.cn/v1/roll/get_roll_list")
CLS_MAX_ITEMS = int(os.getenv("CLS_MAX_ITEMS", "20"))
WALLSTREETCN_ENABLED = os.getenv("WALLSTREETCN_ENABLED", "true").lower() in ("1", "true", "yes", "on")
WALLSTREETCN_LIVES_URL = os.getenv(
    "WALLSTREETCN_LIVES_URL", "https://api-prod.wallstreetcn.com/apiv1/content/lives"
)
WALLSTREETCN_MAX_ITEMS = int(os.getenv("WALLSTREETCN_MAX_ITEMS", "20"))

# ---------- 监控信号 ----------
KLINE_MA_PERIOD = int(os.getenv("KLINE_MA_PERIOD", "50"))       # 1h MA 周期
KLINE_WORKERS = int(os.getenv("KLINE_WORKERS", "12"))           # K线并发数
HOT_TOP_N = int(os.getenv("HOT_TOP_N", "20"))                   # 热门资金榜数量
SIGNAL_JOURNAL_FILE = DATA_DIR / "signals_journal.json"
MONITOR_POOL_FILE = DATA_DIR / "monitor_pool.json"
WATCHLIST_MAX_STOCKS = int(os.getenv("WATCHLIST_MAX_STOCKS", "30"))
# 扫描调度器是否随 web 进程启动。
# true（默认）= 单进程模式，启动即扫描，个人/本机部署最简。
# false = 独立 worker 模式：web 进程不跑扫描，由 `python worker.py`（或 compose
# 里的 zhitou-worker 服务）单独承载，避免扫描线程与请求线程互相拖垮。
# 两种模式可并存（跨进程文件锁保证只有一个进程真正扫描）。
SCHEDULER_IN_WEB = os.getenv("SCHEDULER_IN_WEB", "true").lower() in ("1", "true", "yes", "on")

# ---------- 本地 MySQL（持久化：设置/信号日志/监控池/资金流缓存） ----------
DB_ENABLED = os.getenv("DB_ENABLED", "true").lower() in ("1", "true", "yes", "on")
DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3308"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "root")
DB_NAME = os.getenv("DB_NAME", "stock")

# ---------- 钉钉推送（统一消息出口，加签安全模式） ----------
# 机器人创建：群设置 → 智能群助手 → 自定义机器人（安全设置选「加签」）
DINGTALK_ENABLED = os.getenv("DINGTALK_ENABLED", "true").lower() in ("1", "true", "yes", "on")
DINGTALK_WEBHOOK = os.getenv("DINGTALK_WEBHOOK", "")
DINGTALK_SECRET = os.getenv("DINGTALK_SECRET", "")

# ---------- 动量轮动（三策略 ETF 轮动） ----------
# 每交易日 15:30 后自动增量同步日线
MOMENTUM_AUTO_SYNC = os.getenv("MOMENTUM_AUTO_SYNC", "true").lower() in ("1", "true", "yes", "on")
# 信号变化时推送钉钉（false=只入库看页面）
MOMENTUM_PUSH_ENABLED = os.getenv("MOMENTUM_PUSH_ENABLED", "true").lower() in ("1", "true", "yes", "on")
# 每日研判 / 行情总结也走钉钉推送（见 services/daily_push.py）
DAILY_PUSH_ENABLED = os.getenv("DAILY_PUSH_ENABLED", "true").lower() in ("1", "true", "yes", "on")

# ---------- 问财（可选，需 Cookie） ----------
WENCAI_ENABLED = os.getenv("WENCAI_ENABLED", "false").lower() in ("1", "true", "yes", "on")
WENCAI_COOKIE = os.getenv("WENCAI_COOKIE", "")
WENCAI_QUESTION = os.getenv(
    "WENCAI_QUESTION",
    "(最高价/最低价)*100>108且收盘价/开盘价*100>105且最高价>昨天的最高价"
    "且最低价<昨日的最低价且成交额>10亿元",
)
# 宽松问句：保证监控池每天都有问财选股结果（苛刻问句当天可能 0 命中）
WENCAI_QUESTION_LOOSE = os.getenv(
    "WENCAI_QUESTION_LOOSE",
    "成交额大于10亿元；今天涨幅大于3%；不是ST；非停牌",
)
WENCAI_TOP_N = int(os.getenv("WENCAI_TOP_N", "20"))

# 内置热门股票兜底清单（东财热门榜失败时保证监控池有股票）
# 格式: (代码, 名称)
BUILTIN_HOT_STOCKS: list[tuple[str, str]] = [
    ("600519", "贵州茅台"), ("300750", "宁德时代"), ("601318", "中国平安"),
    ("600036", "招商银行"), ("000858", "五粮液"), ("601899", "紫金矿业"),
    ("002594", "比亚迪"), ("300308", "中际旭创"), ("688981", "中芯国际"),
    ("601127", "赛力斯"), ("600900", "长江电力"), ("000333", "美的集团"),
    ("600030", "中信证券"), ("002475", "立讯精密"), ("601012", "隆基绿能"),
    ("600276", "恒瑞医药"), ("000725", "京东方A"), ("601888", "中国中免"),
    ("600887", "伊利股份"), ("002415", "海康威视"), ("601668", "中国建筑"),
    ("600309", "万华化学"), ("002371", "北方华创"), ("688041", "海光信息"),
    ("300059", "东方财富"), ("601398", "工商银行"), ("600028", "中国石化"),
    ("601857", "中国石油"), ("600941", "中国移动"), ("688111", "金山办公"),
    ("002230", "科大讯飞"), ("300502", "新易盛"), ("603986", "兆易创新"),
    ("600183", "生益科技"), ("300476", "胜宏科技"), ("601138", "工业富联"),
    ("000977", "浪潮信息"), ("002049", "紫光国微"), ("688008", "澜起科技"),
    ("603501", "韦尔股份"), ("688256", "寒武纪"), ("002920", "德赛西威"),
    ("601689", "拓普集团"), ("603259", "药明康德"),
]

# ---------- 内置 ETF 清单（腾讯行情直连兜底，覆盖全市场主流 300+ 只） ----------
# 格式: (代码, 名称, 类别)
_BUILTIN_ETFS_RAW: list[tuple[str, str, str]] = [
    # ===== 宽基指数 =====
    ("510300", "沪深300ETF", "宽基"), ("510500", "中证500ETF", "宽基"),
    ("510050", "上证50ETF", "宽基"), ("159919", "沪深300ETF", "宽基"),
    ("159915", "创业板ETF", "宽基"), ("588000", "科创50ETF", "宽基"),
    ("512100", "中证1000ETF", "宽基"), ("159901", "深证100ETF", "宽基"),
    ("510180", "上证180ETF", "宽基"), ("510310", "沪深300ETF易方达", "宽基"),
    ("510330", "沪深300ETF华夏", "宽基"), ("159949", "创业板50ETF", "宽基"),
    ("588080", "科创板50ETF", "宽基"), ("588060", "科创50ETF", "宽基"),
    ("159922", "中证500ETF", "宽基"), ("512510", "中证500ETF", "宽基"),
    ("159629", "中证1000ETF", "宽基"), ("159845", "中证1000ETF", "宽基"),
    ("512040", "国联安中证1000", "宽基"),
    ("159531", "中证2000ETF", "宽基"), ("588330", "双创50ETF", "宽基"),
    ("159780", "双创50ETF", "宽基"), ("512160", "MSCI中国A50ETF", "宽基"),
    ("560050", "MSCI中国A50ETF", "宽基"), ("159603", "双创ETF", "宽基"),
    ("510210", "上证综指ETF", "宽基"), ("159974", "中证100ETF", "宽基"),
    ("512390", "MSCI中国ETF", "宽基"), ("510850", "工银上证50ETF", "宽基"),
    ("510710", "上50ETF", "宽基"), ("159968", "中证1000ETF", "宽基"),
    ("512990", "MSCIA股ETF", "宽基"),
    # ===== 策略 / 红利 =====
    ("510880", "红利ETF", "策略"), ("515180", "红利低波ETF", "策略"),
    ("512890", "红利低波ETF", "策略"), ("515080", "中证红利ETF", "策略"),
    ("563020", "红利低波ETF易方达", "策略"), ("159708", "红利ETF", "策略"),
    ("515100", "红利低波100ETF", "策略"), ("563180", "红利国企ETF", "策略"),
    ("560520", "央企红利ETF", "策略"), ("512530", "红利低波ETF", "策略"),
    ("159905", "深红利ETF", "策略"),
    ("563000", "红利低波ETF", "策略"), ("515520", "红利价值ETF", "策略"),
    ("516530", "红利质量ETF", "策略"),
    ("563010", "央企红利ETF", "策略"), ("515890", "红利国企ETF", "策略"),
    # ===== 科技 / 半导体 / AI / 数字经济 =====
    ("512480", "半导体ETF", "科技"), ("512760", "芯片ETF", "科技"),
    ("159995", "芯片ETF", "科技"), ("159813", "芯片ETF", "科技"),
    ("159801", "半导体ETF", "科技"), ("516350", "半导体设备ETF", "科技"),
    ("159516", "半导体设备ETF", "科技"), ("588200", "科创芯片ETF", "科技"),
    ("588290", "科创芯片ETF", "科技"), ("159819", "人工智能ETF", "科技"),
    ("515070", "人工智能ETF", "科技"), ("159869", "人工智能ETF", "科技"),
    ("517360", "人工智能ETF", "科技"), ("512720", "计算机ETF", "科技"),
    ("159852", "软件ETF", "科技"), ("515230", "软件ETF", "科技"),
    ("516510", "云计算ETF", "科技"), ("159890", "云计算ETF", "科技"),
    ("515580", "大数据ETF", "科技"), ("516630", "大数据50ETF", "科技"),
    ("516010", "游戏ETF", "科技"), ("516770", "游戏ETF", "科技"),
    ("515980", "人工智能50ETF", "科技"), ("516000", "数据要素ETF", "科技"),
    ("562910", "信创ETF", "科技"), ("159537", "信创ETF", "科技"),
    ("516190", "数据ETF", "科技"), ("159636", "算力ETF", "科技"),
    ("561700", "算力ETF", "科技"), ("159658", "数字经济ETF", "科技"),
    ("562200", "数字经济ETF", "科技"), ("516030", "芯片产业ETF", "科技"),
    ("562340", "信息技术ETF", "科技"), ("512220", "科技ETF", "科技"),
    ("515750", "科技龙头ETF", "科技"), ("515050", "5GETF", "科技"),
    ("159994", "5GETF", "科技"), ("516880", "通信ETF", "科技"),
    ("515880", "通信ETF", "科技"), ("159519", "通信ETF", "科技"),
    ("159786", "金融科技ETF", "科技"), ("516860", "金融科技ETF", "科技"),
    # ===== 制造 / 新能源 / 机器人 =====
    ("516110", "汽车ETF", "制造"), ("515030", "新能源车ETF", "新能源"),
    ("159806", "新能源车ETF", "新能源"), ("515700", "新能源车ETF", "新能源"),
    ("516090", "新能源车ETF", "新能源"), ("159875", "新能源ETF", "新能源"),
    ("516160", "新能源ETF", "新能源"), ("159755", "电池ETF", "新能源"), ("561160", "电池ETF", "新能源"),
    ("561910", "电池ETF", "新能源"), ("159840", "锂电池ETF", "新能源"),
    ("516390", "储能ETF", "新能源"), ("159566", "储能ETF", "新能源"),
    ("515790", "光伏ETF", "新能源"), ("159857", "光伏ETF", "新能源"),
    ("159515", "机器人ETF", "制造"), ("562500", "机器人ETF", "制造"),
    ("516970", "工业母机ETF", "制造"), ("159886", "机械ETF", "制造"),
    ("516550", "高端装备ETF", "制造"), ("159702", "智能制造ETF", "制造"),
    ("159876", "汽车ETF", "制造"), ("159512", "汽车零部件ETF", "制造"),
    ("561100", "智慧汽车ETF", "制造"), ("159570", "智能驾驶ETF", "制造"),
    # ===== 消费 / 医药 =====
    ("512690", "酒ETF", "消费"), ("159928", "消费ETF", "消费"),
    ("510150", "消费ETF", "消费"), ("515170", "食品饮料ETF", "消费"),
    ("159843", "食品饮料ETF", "消费"), ("159766", "旅游ETF", "消费"),
    ("516260", "家电ETF", "消费"), ("159996", "家电ETF", "消费"),
    ("159825", "农业ETF", "农业"), ("159865", "养殖ETF", "农业"),
    ("516760", "农业ETF", "农业"), ("562800", "农牧ETF", "农业"),
    ("512170", "医疗ETF", "医药"), ("159929", "医药ETF", "医药"),
    ("159938", "医药卫生ETF", "医药"), ("512290", "生物医药ETF", "医药"),
    ("159839", "生物医药ETF", "医药"), ("159992", "创新药ETF", "医药"),
    ("515120", "创新药ETF", "医药"), ("159748", "创新药ETF", "医药"),
    ("513120", "港股创新药ETF", "医药"), ("560800", "创新药ETF", "医药"),
    ("512610", "医药50ETF", "医药"), ("159859", "医疗器械ETF", "医药"),
    ("159883", "医疗器械ETF", "医药"),
    ("159657", "疫苗生物ETF", "医药"), ("562890", "中药ETF", "医药"),
    ("159647", "中药ETF", "医药"), ("512010", "医药ETF", "医药"),
    ("516950", "生物医药ETF", "医药"), ("159559", "中证医疗ETF", "医药"),
    # ===== 金融 / 周期 / 军工 =====
    ("512800", "银行ETF", "金融"), ("512880", "证券ETF", "金融"),
    ("512000", "券商ETF", "金融"), ("159842", "证券ETF", "金融"),
    ("510230", "金融ETF", "金融"), ("512700", "银行ETF", "金融"),
    ("159887", "银行ETF", "金融"),
    ("512070", "非银金融ETF", "金融"),
    ("512200", "房地产ETF", "周期"), ("159707", "房地产ETF", "周期"),
    ("512400", "有色金属ETF", "周期"), ("515210", "钢铁ETF", "周期"),
    ("159895", "钢铁ETF", "周期"), ("512580", "环保ETF", "周期"),
    ("159930", "能源ETF", "周期"), ("515220", "煤炭ETF", "周期"),
    ("159897", "煤炭ETF", "周期"), ("516100", "化工ETF", "周期"),
    ("159870", "化工ETF", "周期"), ("159745", "建材ETF", "周期"), ("516750", "建材ETF", "周期"),
    ("561360", "油气ETF", "周期"), ("159785", "石化ETF", "周期"),
    ("159611", "电力ETF", "公用"), ("561560", "电力ETF", "公用"),
    ("159656", "绿电ETF", "公用"),
    ("561170", "绿色电力ETF", "公用"), ("512660", "军工ETF", "军工"),
    ("512710", "军工龙头ETF", "军工"), ("515020", "军工ETF", "军工"),
    ("512560", "军工ETF易方达", "军工"), ("159543", "国防ETF", "军工"),
    ("512860", "国防军工ETF", "军工"), ("159703", "军工ETF", "军工"),
    # ===== 主题 / 央企国企 =====
    ("515900", "央企创新ETF", "主题"), ("512950", "央企改革ETF", "主题"),
    ("159959", "央企ETF", "主题"), ("515600", "国企红利ETF", "主题"),
    ("512970", "央企共赢ETF", "主题"), ("561580", "央企红利ETF", "主题"),
    ("517090", "一带一路ETF", "主题"), ("515990", "一带一路ETF", "主题"),
    ("516150", "大湾区ETF", "主题"), ("159841", "深圳本地ETF", "主题"),
    ("159000", "数字经济ETF", "主题"), ("159906", "碳中和ETF", "主题"),
    ("159639", "碳中和ETF", "主题"), ("562030", "绿色电力ETF", "主题"),
    ("517050", "黄金股ETF", "主题"), ("517160", "有色矿业ETF", "主题"),
    ("512750", "有色矿业ETF", "主题"), ("159690", "专精特新ETF", "主题"),
    ("516670", "专精特新ETF", "主题"), ("159602", "ESG300ETF", "主题"),
    ("516680", "ESGETF", "主题"), ("561950", "稀有金属ETF", "主题"),
    ("159672", "稀有金属ETF", "主题"), ("515870", "稀土ETF", "主题"),
    ("159713", "稀土ETF", "主题"),
    # ===== 跨境 ETF =====
    ("513100", "纳指ETF", "跨境"), ("513500", "标普500ETF", "跨境"),
    ("159941", "纳指ETF", "跨境"), ("159666", "纳斯达克100ETF", "跨境"),
    ("159632", "纳斯达克100ETF", "跨境"), ("513850", "纳斯达克ETF", "跨境"),
    ("513050", "中概互联ETF", "跨境"), ("159605", "中概互联ETF", "跨境"),
    ("513180", "恒生科技ETF", "跨境"), ("159740", "恒生科技ETF", "跨境"),
    ("513130", "恒生科技ETF", "跨境"), ("513330", "恒生互联网ETF", "跨境"),
    ("513200", "恒生互联网ETF", "跨境"), ("510900", "H股ETF", "跨境"),
    ("159920", "恒生ETF", "跨境"), ("513600", "恒生ETF", "跨境"),
    ("513150", "港股通50ETF", "跨境"), ("513660", "港股通ETF", "跨境"),
    ("513280", "港股通互联网ETF", "跨境"), ("513780", "港股通医药ETF", "跨境"),
    ("513990", "港股通科技ETF", "跨境"), ("513160", "港股消费ETF", "跨境"),
    ("513060", "恒生医疗ETF", "跨境"), ("159892", "恒生医疗ETF", "跨境"),
    ("159866", "日经ETF", "跨境"), ("513520", "日经ETF", "跨境"),
    ("159893", "日经ETF", "跨境"), ("513080", "德国ETF", "跨境"),
    ("513030", "法国CAC40ETF", "跨境"), ("513070", "英国富时100ETF", "跨境"),
    ("513880", "印度ETF", "跨境"), ("159556", "印度基金", "跨境"),
    ("513000", "东南亚科技ETF", "跨境"),
    ("513090", "亚太精选ETF", "跨境"), ("513530", "全球互联ETF", "跨境"),
    # ===== 商品 ETF =====
    ("518880", "黄金ETF", "商品"), ("518800", "黄金ETF", "商品"),
    ("159934", "黄金ETF", "商品"), ("518660", "黄金ETF", "商品"),
    ("159937", "黄金ETF", "商品"), ("159985", "豆粕ETF", "商品"),
    ("159980", "有色金属ETF", "商品"), ("518680", "白银基金", "商品"),
    ("161226", "白银基金", "商品"), ("159981", "能源化工ETF", "商品"),
    ("517000", "能源化工ETF", "商品"), ("518900", "黄金股ETF", "商品"),
    ("159830", "原油ETF", "商品"), ("501018", "南方原油", "商品"),
    ("162411", "华宝油气", "商品"), ("160723", "石油基金", "商品"),
    ("159982", "农产品ETF", "商品"), ("562330", "农业ETF", "商品"),
    ("518860", "白银ETF", "商品"),
    # ===== 债券 / 货币 =====
    ("511010", "国债ETF", "债券"), ("511380", "可转债ETF", "债券"),
    ("511260", "十年国债ETF", "债券"), ("511020", "活跃国债ETF", "债券"),
    ("511060", "五年国债ETF", "债券"), ("511090", "国债ETF", "债券"),
    ("511220", "公司债ETF", "债券"), ("511030", "城投债ETF", "债券"),
    ("159972", "5年地债ETF", "债券"), ("159978", "短融ETF", "债券"),
    ("511360", "短融ETF", "债券"), ("159649", "信用债ETF", "债券"),
    ("511210", "信用债ETF", "债券"), ("511510", "政金债ETF", "债券"),
    ("159651", "政金债ETF", "债券"), ("159810", "中证转债ETF", "债券"),
    ("159911", "可转债ETF", "债券"), ("159936", "优化国债ETF", "债券"),
    ("511880", "银华日利", "货币"), ("511990", "华宝添益", "货币"),
    ("511830", "建信添益", "货币"), ("511680", "货币ETF", "货币"),
    ("511660", "货币ETF", "货币"), ("511690", "交易货币", "货币"),
    ("511800", "货币ETF", "货币"), ("511820", "货币ETF", "货币"),
    ("511850", "货币ETF", "货币"), ("511950", "货币ETF", "货币"),
    ("511960", "货币ETF", "货币"), ("511980", "货币ETF", "货币"),
    ("159003", "货币ETF", "货币"), ("511970", "货币ETF", "货币"),
    ("511920", "货币ETF", "货币"), ("511870", "货币ETF", "货币"),
]

# ---------- 内置美股 ETF 清单（腾讯行情直连，主流美股 ETF） ----------
# 格式: (代码, 名称, 类别)
_BUILTIN_US_ETFS_RAW: list[tuple[str, str, str]] = [
    # ===== 宽基指数 =====
    ("SPY", "标普500 ETF", "宽基"), ("QQQ", "纳指100 ETF", "宽基"),
    ("DIA", "道琼斯 ETF", "宽基"), ("IWM", "罗素2000 ETF", "宽基"),
    ("VTI", "全市场 ETF", "宽基"), ("VOO", "标普500 ETF-Vanguard", "宽基"),
    ("IVV", "标普500 ETF-iShares", "宽基"), ("VEA", "发达市场ETF", "宽基"),
    ("VWO", "新兴市场ETF", "宽基"), ("EFA", "EAFE国际ETF", "宽基"),
    ("EEM", "新兴市场ETF-iShares", "宽基"),
    # ===== 行业 ETF =====
    ("XLK", "科技精选行业ETF", "行业"), ("XLE", "能源精选行业ETF", "行业"),
    ("XLV", "医疗精选行业ETF", "行业"), ("XLI", "工业精选行业ETF", "行业"),
    ("XLY", "消费精选行业ETF", "行业"), ("XLP", "必需消费ETF", "行业"),
    ("XLF", "金融精选行业ETF", "行业"), ("XLU", "公用事业ETF", "行业"),
    ("XLB", "材料精选行业ETF", "行业"), ("XLRE", "房地产ETF", "行业"),
    ("XLC", "通信服务ETF", "行业"), ("XBI", "生物科技ETF", "行业"),
    ("IBB", "生物科技ETF-iShares", "行业"),
    # ===== 科技/主题 =====
    ("SMH", "半导体ETF", "科技"), ("SOXX", "半导体ETF-iShares", "科技"),
    ("TQQQ", "纳指3倍做多ETF", "杠杆"), ("SQQQ", "纳指3倍做空ETF", "杠杆"),
    ("SPXL", "标普3倍做多ETF", "杠杆"), ("ARKK", "创新ETF", "主题"),
    ("ARKW", "下一代互联网ETF", "主题"), ("ARKG", "基因革命ETF", "主题"),
    ("KWEB", "中概互联网ETF", "主题"), ("FXI", "中国大盘股ETF", "主题"),
    ("GDX", "金矿ETF", "主题"), ("GDXJ", "小型金矿ETF", "主题"),
    # ===== 商品/债券 =====
    ("GLD", "黄金ETF", "商品"), ("IAU", "黄金ETF-iShares", "商品"),
    ("SLV", "白银ETF", "商品"), ("USO", "原油ETF", "商品"),
    ("TLT", "20年+国债ETF", "债券"), ("IEF", "7-10年国债ETF", "债券"),
    ("SHY", "1-3年国债ETF", "债券"), ("AGG", "综合债券ETF", "债券"),
    ("BND", "总债券市场ETF", "债券"), ("LQD", "投资级公司债ETF", "债券"),
    ("HYG", "高收益债ETF", "债券"), ("JNK", "高收益债ETF-iShares", "债券"),
]

def _dedupe_etf_list(rows: list[tuple[str, str, str]], label: str) -> list[tuple[str, str, str]]:
    """按代码去重（保留首次出现的名称）。

    旧清单里同一代码被写了两个不同名称（如 159985 同时是「深证50ETF」和「豆粕ETF」），
    会导致榜单出现重复行、名称错乱。这里统一去重并把冲突打到日志，便于后续修正代码。
    """
    import logging

    seen: dict[str, str] = {}
    out: list[tuple[str, str, str]] = []
    conflicts: list[str] = []
    for code, name, cat in rows:
        if code in seen:
            conflicts.append(f"{code}({name}) ↔ 已被 {seen[code]} 占用")
            continue
        seen[code] = name
        out.append((code, name, cat))
    if conflicts:
        logging.getLogger(__name__).warning(
            "%s 清单发现 %d 条重复代码，已按首次出现去重（请核对并修正其中的错误代码）: %s",
            label, len(conflicts), "; ".join(conflicts),
        )
    return out


BUILTIN_ETFS: list[tuple[str, str, str]] = _dedupe_etf_list(_BUILTIN_ETFS_RAW, "A股ETF")
BUILTIN_US_ETFS: list[tuple[str, str, str]] = _dedupe_etf_list(_BUILTIN_US_ETFS_RAW, "美股ETF")

# 启动自检：去重后不应再存在重复代码（防止后续手改清单时再次引入冲突）
assert len({c for c, _n, _t in BUILTIN_ETFS}) == len(BUILTIN_ETFS), "BUILTIN_ETFS 存在重复代码"
assert len({c for c, _n, _t in BUILTIN_US_ETFS}) == len(BUILTIN_US_ETFS), "BUILTIN_US_ETFS 存在重复代码"


# 代码 → 交易所前缀（腾讯行情格式）
def tencent_symbol(code: str) -> str:
    """将代码转为腾讯行情代码（sh/sz/bj/hk/us/kr 等前缀）。

    注意：腾讯行情对美股代码大小写敏感（如 usSPY），字母代码需保持/恢复大写。
    """
    code = str(code).strip().lower()
    # 已带交易所前缀（含全球市场）直接透传
    if code.startswith(("sh", "sz", "bj", "hk", "kr", "uk", "jp", "gb", "de", "fr")):
        return code
    if code.startswith("us"):
        # 美股代码恢复大写（腾讯只认 usSPY / usQQQ 形式）
        return "us" + code[2:].upper()
    if code.startswith(("5", "6", "9")):
        return f"sh{code}"
    if code.startswith(("0", "1", "2", "3")):
        return f"sz{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return f"sh{code}"


# ---------- 认证与权限 ----------
# 安全提示：
#   1) AUTH_ENABLED 默认关闭 —— 仅适合纯本机开发。一旦通过 cloudflared / 反代
#      暴露到公网，必须在 .env 中设为 true，否则所有业务接口裸奔。
#   2) AUTH_PASSWORD 不再内置弱口令兜底。未显式配置时置空，login() 会直接
#      拒绝（见 services/auth.py 的 must_set_password 校验），避免"忘了配 → 默认口令可登"。
AUTH_ENABLED = os.getenv("AUTH_ENABLED", "false").lower() in ("1", "true", "yes", "on")
AUTH_SECRET_KEY = os.getenv("AUTH_SECRET_KEY", "")
AUTH_USERNAME = os.getenv("AUTH_USERNAME", "admin")
AUTH_PASSWORD = os.getenv("AUTH_PASSWORD", "")
AUTH_ROLE = os.getenv("AUTH_ROLE", "admin")  # admin / viewer
# 可选：多用户 JSON，如 [{"username":"admin","password":"...","role":"admin"}]
AUTH_USERS_JSON = os.getenv("AUTH_USERS_JSON", "")

# 弱口令黑名单：即便用户显式配置，也在启动时告警（不阻断，避免锁死现场）。
WEAK_PASSWORDS = {"youlong", "123456", "password", "admin", "root", "888888", "abc123"}

# 大盘指数配置：腾讯代码 → 显示名称
MARKET_INDEXES: list[tuple[str, str]] = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
    ("hkHSI", "恒生指数"),
    ("hkHSTECH", "恒生科技"),
    ("krKOSPI", "韩国KOSPI"),
    ("usDJI", "道琼斯"),
    ("usIXIC", "纳斯达克"),
    ("usINX", "标普500"),
]
