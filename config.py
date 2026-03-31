# SLS 控制台接口配置
SLS_API_URL = "https://sls.console.aliyun.com/console/logs/getLogs.json"
SLS_PROJECT = "whsh-log"
SLS_LOGSTORE = "prod"
SLS_REGION = "cn-shenzhen"

# 日志平台登录配置（自动获取 slsAccessToken）
RDMS_BASE_URL = "https://rdms.jucai365.com"
RDMS_USERNAME = "admin"
RDMS_PASSWORD = "2336066lxh"

# 查询最近多少分钟的日志（与 cron 间隔对齐）
QUERY_INTERVAL_MINUTES = 5

# SLS 查询语句（只查询真正的 ERROR 和包含异常的 WARN 级别日志）
# 使用日志级别字段精确匹配，避免误匹配包含 "ERROR" 文本的 INFO 日志
ERROR_QUERY = "(level: ERROR OR (level: WARN AND (Exception OR leak OR timeout OR deadlock))) | with_pack_meta"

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
    # MyBatis/JDBC SQL 日志特征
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
]

# 单次最多拉取条数
MAX_LOG_LINES = 100

# 钉钉机器人 Webhook
DINGTALK_WEBHOOK = "https://oapi.dingtalk.com/robot/send?access_token=707a896d9f9b774b65b3980af96b81e85753550b9ad6cb4d1d38505d8628477a"
DINGTALK_SECRET = ""

# Claude API
ANTHROPIC_API_KEY = "sk-ant-oat01-94f8f620009ae8ae5aac6e4f222a3e284719d5a07c95bcbbc15e97b593b8ce58"
CLAUDE_MODEL = "claude-sonnet-4-5"

# 每次最多分析多少条不同的报错
MAX_ERRORS_TO_ANALYZE = 5
