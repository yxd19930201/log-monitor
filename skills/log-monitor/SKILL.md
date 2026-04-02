---
name: log-monitor
description: 线上日志监控，自动拉取阿里云 SLS 报错日志，调用 Claude 分析根因，通过钉钉机器人推送技术群
user-invocable: true
---

# 线上日志监控

立即执行一次线上日志检查：拉取阿里云 SLS 最新报错日志，调用 Claude 分析原因，并通过钉钉机器人推送到技术群。

## 执行步骤

1. 确认环境变量或 `config.py` 中的配置已填写完整
2. 运行监控脚本：

```bash
cd <项目目录>
python log_monitor.py
```

## 环境变量配置（推荐）

在 shell 环境或 `.env` 文件中设置以下变量：

```bash
# 内部运维平台（用于自动登录获取 SLS Token）
export RDMS_BASE_URL="https://your-rdms.example.com"
export RDMS_USERNAME="your_username"
export RDMS_PASSWORD="your_password"

# 阿里云 SLS
export SLS_PROJECT="your-sls-project"
export SLS_LOGSTORE="your-logstore"
export SLS_REGION="cn-shenzhen"

# 钉钉机器人
export DINGTALK_WEBHOOK="https://oapi.dingtalk.com/robot/send?access_token=xxxx"
export DINGTALK_SECRET=""           # 未开启加签则留空

# Claude API
export ANTHROPIC_API_KEY="sk-ant-xxxxx"
export CLAUDE_MODEL="claude-sonnet-4-5"
```

## 配置项说明

| 配置项 | 说明 | 必填 |
|--------|------|------|
| `RDMS_BASE_URL` | 内部运维平台地址（用于自动登录获取 SLS Token） | 是 |
| `RDMS_USERNAME` | 运维平台登录用户名 | 是 |
| `RDMS_PASSWORD` | 运维平台登录密码 | 是 |
| `SLS_PROJECT` | 阿里云 SLS Project 名称 | 是 |
| `SLS_LOGSTORE` | 阿里云 SLS Logstore 名称 | 是 |
| `SLS_REGION` | SLS 所在地域，如 `cn-shenzhen` | 是 |
| `DINGTALK_WEBHOOK` | 钉钉机器人 Webhook 完整 URL | 是 |
| `DINGTALK_SECRET` | 钉钉机器人加签 Secret（未开启加签则留空） | 否 |
| `ANTHROPIC_API_KEY` | Claude API Key | 是 |
| `CLAUDE_MODEL` | Claude 模型 ID，默认 `claude-sonnet-4-5` | 否 |

## 工作原理

```
运维平台登录（Selenium 无头浏览器）
    ↓
获取 SLS sls_ticket（访问令牌）
    ↓
拦截 getLogs.json 响应，拉取最新日志
    ↓
Python 侧过滤（仅保留 ERROR 级别 / WARN+异常堆栈）
    ↓
Claude 分析根因（批量，最多 5 条不同报错）
    ↓
去重（1小时内同类报错不重复推送）
    ↓
钉钉 Markdown 消息推送
```

## 噪音过滤规则

脚本会自动过滤以下无意义日志，避免误报：

- `INFO` / `WARN` 无异常堆栈的日志
- MyBatis SQL 打印日志（`==> Preparing:` 等）
- Spring 配置中心日志（`ConfigServicePropertySourceLocator`）
- XXL-Job 心跳日志（`XxlJobRemotingUtil`、`ExecutorRegistryThread`）
- Spring 异常处理器 Resolved 日志（真正的错误在别处）

可在 `config.py` 的 `INFRA_KEYWORDS` 中自定义追加过滤关键词。

## 自定义报错过滤

修改 `config.py` 中的 `ERROR_QUERY`，使用 SLS 查询语法：

```python
# 只看特定服务的报错
ERROR_QUERY = 'service: payment AND (level: ERROR OR "Exception")'
```

## 定时运行（Linux cron）

每 5 分钟检查一次：

```bash
*/5 * * * * cd /path/to/log-monitor && python log_monitor.py >> /var/log/log_monitor.log 2>&1
```

## Python 依赖

```bash
pip install -r requirements.txt
```

依赖项：

- `anthropic>=0.40.0` — Claude API 客户端
- `httpx>=0.27.0` — HTTP 客户端（Claude 所需）
- `requests>=2.31.0` — HTTP 请求
- `selenium>=4.0.0` — 无头浏览器（自动登录、拦截日志）
- `Pillow>=10.0.0` — 验证码图片处理
- `pycryptodome>=3.0.0` — RSA 密码加密
- `aliyun-log-python-sdk>=0.6.0` — 阿里云 SLS SDK（备用）

## 注意事项

- 脚本使用 **Selenium + Chrome 无头浏览器**，需要本机安装 Chrome 并配置 chromedriver
- 登录过程会自动识别**算术验证码**（通过 Claude Vision），最多重试 5 次
- 推送去重缓存保存在 `.sent_cache.json`，1 小时内同类报错不重复推送
- 生产环境建议通过**环境变量**传入敏感信息，不要将 `config.py` 提交到 Git
