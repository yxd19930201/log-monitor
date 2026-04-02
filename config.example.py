import os

# ─── 内部运维平台（用于自动登录获取 SLS Token） ────────────────────────────────
RDMS_BASE_URL = os.environ.get("RDMS_BASE_URL", "https://your-rdms.example.com")
RDMS_USERNAME = os.environ.get("RDMS_USERNAME", "your_username")
RDMS_PASSWORD = os.environ.get("RDMS_PASSWORD", "your_password")

# ─── 阿里云 SLS ──────────────────────────────────────────────────────────────
SLS_API_URL = "https://sls.console.aliyun.com/console/logs/getLogs.json"
SLS_PROJECT = os.environ.get("SLS_PROJECT", "your-sls-project")
SLS_LOGSTORE = os.environ.get("SLS_LOGSTORE", "prod")
SLS_REGION = os.environ.get("SLS_REGION", "cn-shenzhen")

# ─── 查询配置 ─────────────────────────────────────────────────────────────────
# 查询最近多少分钟的日志（与 cron 间隔对齐）
QUERY_INTERVAL_MINUTES = 5

# SLS 查询语句（拉取所有日志，在 Python 侧进行精确过滤）
ERROR_QUERY = "* | with_pack_meta"

# 单次最多拉取条数
MAX_LOG_LINES = 100

# 每次最多分析多少条不同的报错
MAX_ERRORS_TO_ANALYZE = 5

# ─── 噪音过滤 ─────────────────────────────────────────────────────────────────
# 级别过滤：第一行是这些级别且无异常堆栈则跳过
NOISE_KEYWORDS = [
    " WARN ",
    "  WARN  ",
    " INFO ",
    "  INFO  ",
]

# 基础设施噪音：无论级别和堆栈，直接跳过
INFRA_KEYWORDS = [
    "ConfigServicePropertySourceLocator",
    "XxlJobRemotingUtil",
    "ExecutorRegistryThread",
    "Bootstrap Success",
    "==>  Preparing:",
    "==> Parameters:",
    "<==      Total:",
    "<==    Columns:",
    "<==        Row:",
    "SqlSession",
    "Creating a new SqlSession",
    "JDBC Connection",
    "will not be managed by Spring",
    "was not registered for synchronization",
    "Resolved [",
]

# ─── 钉钉机器人 ───────────────────────────────────────────────────────────────
DINGTALK_WEBHOOK = os.environ.get("DINGTALK_WEBHOOK", "https://oapi.dingtalk.com/robot/send?access_token=YOUR_TOKEN")
DINGTALK_SECRET = os.environ.get("DINGTALK_SECRET", "")

# ─── Claude API ───────────────────────────────────────────────────────────────
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "sk-ant-YOUR_KEY")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-5")
