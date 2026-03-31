# BUG 监控系统

线上日志监控系统，自动拉取阿里云 SLS 报错日志，使用 Claude AI 分析原因，并通过钉钉机器人推送到技术群。

## 功能特性

- 自动登录阿里云 SLS 控制台（使用 Claude Vision 识别验证码）
- 定时拉取最新报错日志
- 智能过滤噪音日志（INFO/WARN 级别、基础设施日志）
- 使用 Claude AI 分析报错原因
- 自动去重，1小时内相同报错不重复推送
- 钉钉机器人推送报警消息

## 配置说明

编辑 `config.py`，填写以下配置：

| 配置项 | 说明 |
|--------|------|
| `RDMS_BASE_URL` | 日志平台地址 |
| `RDMS_USERNAME` | 登录用户名 |
| `RDMS_PASSWORD` | 登录密码 |
| `SLS_PROJECT` | SLS Project 名称 |
| `SLS_LOGSTORE` | SLS Logstore 名称 |
| `SLS_REGION` | SLS 地域 |
| `DINGTALK_WEBHOOK` | 钉钉机器人 Webhook URL |
| `ANTHROPIC_API_KEY` | Claude API Key |
| `QUERY_INTERVAL_MINUTES` | 查询时间间隔（分钟） |
| `MAX_ERRORS_TO_ANALYZE` | 每次最多分析的报错数 |

## 运行方式

### 手动运行

```bash
python log_monitor.py
```

### 定时运行（cron）

每 5 分钟检查一次：

```bash
*/5 * * * * cd /path/to/log_skill && python log_monitor.py >> /var/log/log_monitor.log 2>&1
```

## 依赖安装

```bash
pip install -r requirements.txt
```

## 技术架构

- **Selenium**: 自动化浏览器操作，拦截网络请求
- **Claude AI**: 验证码识别 + 日志分析
- **阿里云 SLS**: 日志存储和查询
- **钉钉机器人**: 消息推送

## 工作流程

1. 登录日志平台，获取 access_token
2. 调用 getToken 接口，获取 sls_ticket
3. 使用 Selenium 访问 SLS 控制台，拦截日志数据
4. 过滤噪音日志，提取报错信息
5. 调用 Claude 分析报错原因
6. 去重后推送到钉钉群

## 注意事项

- 需要安装 Chrome 浏览器和对应版本的 ChromeDriver
- Claude API 需要有足够的配额
- 钉钉机器人需要配置 IP 白名单或加签
