#!/usr/bin/env python3
"""
线上日志监控脚本
- 通过阿里云 SLS 控制台接口拉取报错日志
- 调用 Claude 分析原因
- 通过钉钉机器人推送到技术群
"""

import hashlib
import hmac
import json
import os
import re
import time
import base64
import urllib.parse
import warnings
from datetime import datetime, timezone, timedelta

import httpx
import requests
import anthropic

import config

# 屏蔽 SSL 警告（本地代理环境）
warnings.filterwarnings("ignore", message="Unverified HTTPS request")


# ─── 自动登录 & Token 管理 ─────────────────────────────────────────────────────


def _recognize_captcha(img_b64: str, media_type: str = "image/png") -> str:
    """用 Claude Vision 识别算术验证码"""
    import io
    from PIL import Image

    # Claude 不支持 gif，取最后一帧转成 png（动图最后一帧是完整画面）
    raw = base64.b64decode(img_b64)
    gif = Image.open(io.BytesIO(raw))
    # 跳到最后一帧
    last_frame = 0
    try:
        while True:
            last_frame = gif.tell()
            gif.seek(last_frame + 1)
    except EOFError:
        gif.seek(last_frame)
    # 放大 3 倍提升识别率
    frame = gif.convert("RGB")
    w, h = frame.size
    frame = frame.resize((w * 3, h * 3), Image.LANCZOS)
    buf = io.BytesIO()
    frame.save(buf, format="PNG")
    img_b64 = base64.b64encode(buf.getvalue()).decode()

    client = anthropic.Anthropic(
        api_key=config.ANTHROPIC_API_KEY,
        http_client=httpx.Client(verify=False),
    )
    msg = client.messages.create(
        model=config.CLAUDE_MODEL,
        max_tokens=20,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_b64}},
            {"type": "text", "text": "这是一个算术验证码图片，请计算图片中的算式结果，只输出数字答案，不要输出任何其他内容。"},
        ]}],
    )
    return msg.content[0].text.strip()


def _encrypt_password(password: str) -> str:
    """用 RSA 公钥加密密码字段（与前端 isEncrypt 逻辑一致，只加密 password）"""
    from Crypto.PublicKey import RSA
    from Crypto.Cipher import PKCS1_v1_5
    import textwrap

    pub_b64 = "MFwwDQYJKoZIhvcNAQEBBQADSwAwSAJBAKoR8mX0rGKLqzcWmOzbfj64K8ZIgOdHnzkXSOVOZbFu/TJhZ7rFAN+eaGkl3C4buccQd/EjEsj9ir7ijT7h96MCAwEAAQ=="
    pem = "-----BEGIN PUBLIC KEY-----\n" + "\n".join(textwrap.wrap(pub_b64, 64)) + "\n-----END PUBLIC KEY-----"
    key = RSA.import_key(pem)
    cipher = PKCS1_v1_5.new(key)
    return base64.b64encode(cipher.encrypt(password.encode("utf-8"))).decode()


def _login() -> str:
    """用 selenium 打开登录页，自动填写账号密码和验证码，拦截 access_token"""
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.chrome.options import Options
    import threading
    import glob

    captured_token = []

    # 用 Chrome DevTools Protocol 拦截网络响应
    def start_driver():
        opts = Options()
        opts.add_argument("--headless")
        opts.add_argument("--disable-gpu")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--ignore-certificate-errors")
        opts.add_argument("--disable-web-security")
        opts.add_argument("--window-size=1280,800")
        opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})
        return webdriver.Chrome(options=opts)

    def cleanup_temp_images():
        """清理当前目录下的临时图片文件"""
        script_dir = os.path.dirname(__file__)
        patterns = ["*.png", "*.jpg", "*.jpeg", "*.gif"]
        deleted_count = 0
        for pattern in patterns:
            for img_file in glob.glob(os.path.join(script_dir, pattern)):
                try:
                    os.remove(img_file)
                    deleted_count += 1
                except Exception as e:
                    pass
        if deleted_count > 0:
            print(f"  [登录] 清理了 {deleted_count} 个临时图片文件")

    print("  [登录] 启动浏览器（无头模式）...")
    driver = start_driver()
    wait = WebDriverWait(driver, 30)

    try:
        driver.get(f"{config.RDMS_BASE_URL}/login")
        print("  [登录] 页面已打开")

        for attempt in range(5):
            print(f"  [登录] 第 {attempt+1} 次尝试，等待验证码图片加载...")
            # 等待验证码图片 src 非空
            wait.until(lambda d: any(
                "data:image" in (el.get_attribute("src") or "")
                for el in d.find_elements(By.CSS_SELECTOR, "img")
            ))

            captcha_img = next(
                el for el in driver.find_elements(By.CSS_SELECTOR, "img")
                if "data:image" in (el.get_attribute("src") or "")
            )
            img_src = captcha_img.get_attribute("src")
            print(f"  [登录] img_src 前50字符: {img_src[:50]}")
            if "," in img_src:
                header, img_b64 = img_src.split(",", 1)
                media_type = header.split(":")[1].split(";")[0] if ":" in header else "image/png"
            else:
                img_b64 = img_src
                media_type = "image/png"
            print(f"  [登录] media_type={media_type}, b64长度={len(img_b64)}")
            captcha = _recognize_captcha(img_b64, media_type)
            print(f"  [登录] 验证码识别: {captcha}")

            # 填写表单
            username_input = wait.until(EC.element_to_be_clickable(
                (By.CSS_SELECTOR, "input[placeholder*='用户名'], input[name='username']")
            ))
            username_input.clear()
            username_input.send_keys(config.RDMS_USERNAME)

            password_input = wait.until(EC.element_to_be_clickable(
                (By.CSS_SELECTOR, "input[placeholder*='密码'], input[name='password'], input[type='password']")
            ))
            password_input.clear()
            password_input.send_keys(config.RDMS_PASSWORD)

            code_input = wait.until(EC.element_to_be_clickable(
                (By.CSS_SELECTOR, "input[placeholder*='验证码'], input[name='code']")
            ))
            code_input.clear()
            code_input.send_keys(captcha)

            login_btn = wait.until(EC.element_to_be_clickable(
                (By.CSS_SELECTOR, "button[type='submit'], .login-btn, button.el-button--primary")
            ))
            print("  [登录] 点击登录按钮...")
            login_btn.click()

            # 等待登录响应
            print("  [登录] 等待登录响应...")
            login_success = False
            for _ in range(15):
                time.sleep(1)
                logs = driver.get_log("performance")
                for entry in logs:
                    msg = json.loads(entry["message"])["message"]
                    if msg.get("method") == "Network.responseReceived":
                        url = msg["params"]["response"]["url"]
                        if "auth/login" in url:
                            req_id = msg["params"]["requestId"]
                            try:
                                body_resp = driver.execute_cdp_cmd("Network.getResponseBody", {"requestId": req_id})
                                body_json = json.loads(body_resp.get("body", "{}"))
                                print(f"  [登录] auth/login 响应: code={body_json.get('code')} msg={body_json.get('msg')}")
                                if body_json.get("code") == 200:
                                    login_data = body_json["data"]
                                    token = login_data["access_token"]
                                    client_id = login_data.get("clientid", "e5cd7e4891bf95d1d19206ce24a7b32e")
                                    print(f"  [登录] 成功，token 前20位: {token[:20]}...")
                                    print(f"  [登录] clientid: {client_id}")
                                    cleanup_temp_images()
                                    return token, client_id
                                else:
                                    login_success = False
                                    break
                            except Exception as e:
                                print(f"  [登录] 解析响应失败: {e}")
                # 检查是否已跳转
                if "/login" not in driver.current_url:
                    token = driver.execute_script("return localStorage.getItem('token') || localStorage.getItem('access_token')")
                    client_id = driver.execute_script("return localStorage.getItem('clientid')")
                    if token:
                        print(f"  [登录] 从 localStorage 获取 token 前20位: {token[:20]}...")
                        cleanup_temp_images()
                        return token, client_id or "e5cd7e4891bf95d1d19206ce24a7b32e"

            # 失败则刷新验证码重试
            print(f"  [登录] 第 {attempt+1} 次失败，刷新验证码重试...")
            captcha_img.click()
            time.sleep(1)

        raise RuntimeError("登录失败，已重试5次")
    finally:
        driver.quit()


def _get_sls_token(access_token: str, client_id: str) -> tuple[str, str]:
    """用 access_token 换取 prodUrl 和 sls_ticket"""
    session = requests.Session()
    session.verify = False

    print(f"  [getToken] 请求 getToken 接口...")
    resp = session.get(
        f"{config.RDMS_BASE_URL}/dev-api/monitor/sls/getToken",
        headers={
            "Authorization": f"Bearer {access_token}",
            "clientid": client_id,
        },
    )
    data = resp.json()
    print(f"  [getToken] 响应 code={data.get('code')} msg={data.get('msg')}")
    if data.get("code") != 200:
        raise RuntimeError(f"获取 slsToken 失败: {data}")

    prod_url = data["data"].get("prodUrl", "")
    match = re.search(r"sls_ticket=([^&]+)", prod_url)
    if not match:
        raise RuntimeError(f"未找到 sls_ticket，响应: {data}")
    sls_ticket = match.group(1)
    print(f"  [getToken] sls_ticket 获取成功")
    return prod_url, sls_ticket


def _fetch_logs_via_http(prod_url: str, sls_ticket: str, from_time: int, to_time: int) -> tuple[list[dict], bool]:
    """直接访问 prodUrl，拦截 getLogs.json 响应"""
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    opts = Options()
    opts.add_argument("--headless")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--ignore-certificate-errors")
    opts.add_argument("--window-size=1280,800")
    # 禁用缓存，确保每次都是新鲜请求
    opts.add_argument("--disable-cache")
    opts.add_argument("--disk-cache-size=0")
    opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})

    driver = webdriver.Chrome(options=opts)
    try:
        # 在 URL 中添加时间戳参数，强制浏览器认为这是新请求
        import random
        cache_buster = f"&_t={int(time.time() * 1000)}&_r={random.randint(1000, 9999)}"
        url_with_cache_buster = prod_url + cache_buster
        print(f"  [getLogs] 访问 prodUrl (带缓存破坏参数)...")
        driver.get(url_with_cache_buster)

        # 第一次尝试：等待 15 秒
        for i in range(15):
            time.sleep(1)
            if i % 5 == 4:
                print(f"  [getLogs] 已等待 {i+1} 秒...")
            for entry in driver.get_log("performance"):
                msg = json.loads(entry["message"])["message"]
                if msg.get("method") != "Network.responseReceived":
                    continue
                url = msg["params"]["response"]["url"]
                # 打印所有拦截到的接口（已注释，减少日志输出）
                # if "sls.console.aliyun.com" in url:
                #     print(f"  [拦截] {url}")
                if "getLogs.json" not in url:
                    continue
                req_id = msg["params"]["requestId"]
                try:
                    body = driver.execute_cdp_cmd("Network.getResponseBody", {"requestId": req_id})
                    result = json.loads(body.get("body", "{}"))
                    code = result.get("code")
                    # print(f"  [getLogs] 完整响应: {json.dumps(result, ensure_ascii=False)[:500]}")
                    if result.get("success") is False or code in ("Unauthorized", "InvalidToken", "ConsoleNeedLogin"):
                        print(f"  [getLogs] 链接已失效，需要重新登录")
                        return [], True
                    raw_logs = result.get("data", [])
                    if isinstance(raw_logs, list):
                        print(f"  [getLogs] 获取到 {len(raw_logs)} 条日志")
                        return raw_logs, False
                except Exception as e:
                    print(f"  [getLogs] 解析失败: {e}")

        # 如果 15 秒内没有拦截到，尝试刷新页面
        print(f"  [getLogs] 15秒内未拦截到数据，尝试刷新页面...")
        driver.refresh()

        # 第二次尝试：再等待 15 秒
        for i in range(15):
            time.sleep(1)
            if i % 5 == 4:
                print(f"  [getLogs] 刷新后已等待 {i+1} 秒...")
            for entry in driver.get_log("performance"):
                msg = json.loads(entry["message"])["message"]
                if msg.get("method") != "Network.responseReceived":
                    continue
                url = msg["params"]["response"]["url"]
                # if "sls.console.aliyun.com" in url:
                #     print(f"  [拦截] {url}")
                if "getLogs.json" not in url:
                    continue
                req_id = msg["params"]["requestId"]
                try:
                    body = driver.execute_cdp_cmd("Network.getResponseBody", {"requestId": req_id})
                    result = json.loads(body.get("body", "{}"))
                    code = result.get("code")
                    # print(f"  [getLogs] 完整响应: {json.dumps(result, ensure_ascii=False)[:500]}")
                    if result.get("success") is False or code in ("Unauthorized", "InvalidToken", "ConsoleNeedLogin"):
                        print(f"  [getLogs] 链接已失效，需要重新登录")
                        return [], True
                    raw_logs = result.get("data", [])
                    if isinstance(raw_logs, list):
                        print(f"  [getLogs] 获取到 {len(raw_logs)} 条日志")
                        return raw_logs, False
                except Exception as e:
                    print(f"  [getLogs] 解析失败: {e}")

        print(f"  [getLogs] 刷新后仍未拦截到 getLogs.json，跳过本次")
        print(f"  [getLogs] 当前URL: {driver.current_url[:100]}")
        return [], False
    finally:
        driver.quit()


def _fetch_logs_via_browser_intercept(prod_url: str) -> tuple[list[dict], bool]:
    """方案A（备选）：浏览器访问 prodUrl，拦截页面自动发出的 getLogs.json 响应"""
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    opts = Options()
    opts.add_argument("--headless")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--ignore-certificate-errors")
    opts.add_argument("--window-size=1280,800")
    opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})

    print(f"  [getLogs-A] 访问 prodUrl，拦截 getLogs.json...")
    driver = webdriver.Chrome(options=opts)
    try:
        driver.get(prod_url)
        for _ in range(30):
            time.sleep(1)
            for entry in driver.get_log("performance"):
                msg = json.loads(entry["message"])["message"]
                if msg.get("method") != "Network.responseReceived":
                    continue
                if "getLogs.json" not in msg["params"]["response"]["url"]:
                    continue
                req_id = msg["params"]["requestId"]
                try:
                    body = driver.execute_cdp_cmd("Network.getResponseBody", {"requestId": req_id})
                    result = json.loads(body.get("body", "{}"))
                    code = result.get("code")
                    if result.get("success") is False or code in ("Unauthorized", "InvalidToken", "ConsoleNeedLogin"):
                        return [], True
                    raw_logs = result.get("data", [])
                    if isinstance(raw_logs, list):
                        print(f"  [getLogs-A] 获取到 {len(raw_logs)} 条日志")
                        return raw_logs, False
                except Exception as e:
                    print(f"  [getLogs-A] 解析失败: {e}")
        return [], True
    finally:
        driver.quit()


def get_sls_token() -> tuple[str, str]:
    """登录并返回 (prod_url, sls_ticket)"""
    print("  重新登录获取 sls_ticket...")
    access_token, client_id = _login()
    prod_url, sls_ticket = _get_sls_token(access_token, client_id)
    print("  登录成功")
    return prod_url, sls_ticket



def fetch_error_logs(prod_url: str, sls_ticket: str) -> tuple[list[dict], bool]:
    """拉取报错日志，返回 (filtered_logs, expired)"""
    raw_logs, expired = _fetch_logs_via_http(prod_url, sls_ticket, 0, 0)
    if expired:
        return [], True

    # Python 侧严格过滤：只保留真正的报错日志
    filtered = []
    filtered_out_infra = 0
    filtered_out_normal = 0

    for log in raw_logs:
        content = log.get("content", "")
        first_line = content.split("\n")[0]

        # 1. 先过滤基础设施噪音（无论级别）
        if any(kw in content for kw in config.INFRA_KEYWORDS):
            filtered_out_infra += 1
            continue

        # 2. 检查是否是真正的 ERROR 级别日志
        is_error = " ERROR " in first_line or "  ERROR  " in first_line

        # 3. 检查是否是包含异常的 WARN 级别日志
        is_warn_with_exception = (
            (" WARN " in first_line or "  WARN  " in first_line) and
            any(k in content for k in ["Exception", "Error:", "Caused by", "leak", "timeout", "deadlock"])
        )

        # 4. 只保留 ERROR 或 WARN+异常 的日志
        if is_error or is_warn_with_exception:
            filtered.append(log)
        else:
            filtered_out_normal += 1
            # 打印被过滤掉的正常日志的第一行（用于调试）
            print(f"  [过滤] 非报错日志: {first_line[:100]}")

    print(f"  [过滤统计] 原始日志: {len(raw_logs)} 条, 保留: {len(filtered)} 条, 过滤基础设施: {filtered_out_infra} 条, 过滤正常日志: {filtered_out_normal} 条")
    return filtered, False


# ─── Claude 分析 ───────────────────────────────────────────────────────────────

def analyze_errors(error_logs: list[dict]) -> list[dict]:
    """调用 Claude 分析报错原因，返回已确认原因的报错列表"""
    # 按 content 去重，同时保留完整的 log 对象
    seen = {}
    for log in error_logs:
        content = log.get("content", "")
        key = content[25:200] if len(content) > 25 else content
        if key not in seen:
            seen[key] = log
        if len(seen) >= config.MAX_ERRORS_TO_ANALYZE:
            break

    log_text = "\n\n".join(
        f"[报错 {i+1}]\n{log.get('content', '')[:2000]}"
        for i, log in enumerate(seen.values())
    )

    client = anthropic.Anthropic(
        api_key=config.ANTHROPIC_API_KEY,
        http_client=httpx.Client(verify=False),
    )
    message = client.messages.create(
        model=config.CLAUDE_MODEL,
        max_tokens=2048,
        messages=[
            {
                "role": "user",
                "content": (
                    "你是一名后端工程师，负责分析线上 Java 服务的报错日志。\n"
                    "请重点关注以下类型的业务报错：\n"
                    "- 订单相关：下单、支付、退款、订单状态流转异常\n"
                    "- 商品相关：商品查询、库存扣减、价格计算异常\n"
                    "- 数据库 SQL 异常：死锁、超时、唯一键冲突\n"
                    "- 第三方接口调用失败：支付宝、微信、物流、供应商接口\n"
                    "- 业务逻辑异常：空指针、参数校验失败、数据不一致\n"
                    "- API 接口异常：请求地址、参数错误、未知异常\n\n"
                    "对每条报错，判断是否能从日志内容直接确定根本原因（无需额外排查）。\n\n"
                    "请严格按以下 JSON 格式返回，不要输出任何其他内容：\n"
                    "[\n"
                    "  {\n"
                    '    "id": 1,\n'
                    '    "confirmed": true,\n'
                    '    "service": "服务名称（从日志中提取，如 order-service、product-service 等）",\n'
                    '    "api": "接口路径（如 /api/order/create，无法确定则填 null）",\n'
                    '    "title": "简短的问题标题",\n'
                    '    "cause": "明确的根本原因（仅在 confirmed=true 时填写）",\n'
                    '    "suggestion": "具体的处理建议"\n'
                    "  }\n"
                    "]\n\n"
                    "confirmed 判断标准（重要）：\n"
                    "- true：只要日志中包含以下任一信息，就应该标记为 true：\n"
                    "  * 明确的请求地址/API 端点（如 /api/order/create）\n"
                    "  * 具体的业务场景（如订单支付、商品查询）\n"
                    "  * 异常类型 + 业务上下文（如 NullPointerException 发生在某个具体接口）\n"
                    "  * 错误码、错误信息、具体字段名\n"
                    "  * 堆栈信息中的类名和方法名\n"
                    "  即使没有完整堆栈，只要能定位到具体的业务场景或接口，就应该推送给开发人员关注\n"
                    "- false：仅当日志完全没有业务上下文，只有纯技术异常类型时才标记为 false\n\n"
                    "service 提取规则：\n"
                    "- 从日志的第一行或线程名中提取服务名，如 [order-service]、[product-service] 等\n"
                    "- 如果没有明确的服务名，根据包名或类名推断（如 com.xxx.order -> order-service）\n"
                    "- 如果无法确定，填写 \"未知服务\"\n\n"
                    "api 提取规则：\n"
                    "- 从日志中提取明确的 HTTP 接口路径，如 /api/order/create、/prod-api/xxx 等\n"
                    "- 可以从请求 URL、RequestMapping 注解、日志打印的接口路径中提取\n"
                    "- 如果日志中没有明确的接口路径，填写 null\n\n"
                    "重要：所有字段值必须是单行字符串，不能包含换行符。\n\n"
                    f"{log_text}"
                ),
            }
        ],
    )

    raw = message.content[0].text.strip()
    # 去掉 markdown 代码块包裹
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        raw = raw.rsplit("```", 1)[0]
    start = raw.find("[")
    end = raw.rfind("]") + 1
    json_str = raw[start:end]
    try:
        items = json.loads(json_str)
    except json.JSONDecodeError as e:
        print(f"  [Claude] JSON 解析失败: {e}")
        print(f"  [Claude] 原始响应（前1000字符）:\n{raw[:1000]}")
        # 清理常见的 JSON 格式问题
        import re
        # 1. 清理字段值内的换行符
        json_str = re.sub(r'(?<=: ")(.*?)(?=")', lambda m: m.group(0).replace("\n", " "), json_str, flags=re.DOTALL)
        # 2. 清理多余的逗号（如 },] 或 ,}）
        json_str = re.sub(r',\s*([}\]])', r'\1', json_str)
        # 3. 清理未转义的引号
        json_str = re.sub(r'(?<!\\)"(?=\w)', r'\\"', json_str)
        try:
            items = json.loads(json_str)
        except json.JSONDecodeError as e2:
            print(f"  [Claude] 清理后仍然失败: {e2}")
            print(f"  [Claude] 清理后的 JSON（前1000字符）:\n{json_str[:1000]}")
            return []
    return [item for item in items if item.get("confirmed")]


# ─── 去重 ─────────────────────────────────────────────────────────────────────

SENT_CACHE_FILE = os.path.join(os.path.dirname(__file__), ".sent_cache.json")
# 1小时内同类报错不重复推送
CACHE_TTL_HOURS = 1


def _load_cache() -> dict:
    if not os.path.exists(SENT_CACHE_FILE):
        return {}
    with open(SENT_CACHE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_cache(cache: dict) -> None:
    # 清理过期条目
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=CACHE_TTL_HOURS)).isoformat()
    cache = {k: v for k, v in cache.items() if v > cutoff}
    with open(SENT_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)


def _fingerprint(item: dict) -> str:
    key = f"{item.get('title', '')}|{item.get('cause', '')}"
    return hashlib.md5(key.encode("utf-8")).hexdigest()


def filter_new(confirmed: list[dict]) -> list[dict]:
    """过滤掉已推送过的报错，返回新增的"""
    cache = _load_cache()
    new_items = []
    for item in confirmed:
        fp = _fingerprint(item)
        if fp not in cache:
            new_items.append((fp, item))
    return new_items


def mark_sent(fps: list[str]) -> None:
    cache = _load_cache()
    now = datetime.now(timezone.utc).isoformat()
    for fp in fps:
        cache[fp] = now
    _save_cache(cache)




def _dingtalk_sign() -> tuple[str, str]:
    timestamp = str(round(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{config.DINGTALK_SECRET}"
    hmac_code = hmac.new(
        config.DINGTALK_SECRET.encode("utf-8"),
        string_to_sign.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
    return timestamp, sign


def send_dingtalk(new_items: list[tuple], time_range: str) -> None:
    title = f"【线上报错警告】{len(new_items)} 个已确认问题"
    items_md = "\n\n".join(
        f"**{item['title']}**\n\n"
        f"- 服务：{item.get('service', '未知服务')}\n"
        + (f"- 接口：{item['api']}\n" if item.get('api') else "")
        + f"- 原因：{item['cause']}\n"
        f"- 建议：{item['suggestion']}"
        for _, item in new_items
    )
    body = (
        f"## {title}\n\n"
        f"**检测时间段：** {time_range}\n\n"
        "---\n\n"
        f"{items_md}"
    )

    payload = {
        "msgtype": "markdown",
        "markdown": {"title": title, "text": body},
        "at": {"isAtAll": False},
    }

    url = config.DINGTALK_WEBHOOK
    if config.DINGTALK_SECRET:
        timestamp, sign = _dingtalk_sign()
        url = f"{url}&timestamp={timestamp}&sign={sign}"

    resp = requests.post(url, json=payload, timeout=10, verify=False)
    print(f"  [钉钉] HTTP {resp.status_code}, 响应: {resp.text}")
    resp.raise_for_status()
    result = resp.json()
    if result.get("errcode") != 0:
        raise RuntimeError(f"钉钉推送失败: {result}")
    print(f"  [钉钉] 推送成功")


# ─── 主流程 ────────────────────────────────────────────────────────────────────

def run_once(prod_url: str, sls_ticket: str) -> bool:
    """执行一次日志检查，返回 expired 标志"""
    now_str = datetime.now().strftime('%H:%M:%S')
    print(f"[{now_str}] 开始拉取 SLS 日志...")

    error_logs, expired = fetch_error_logs(prod_url, sls_ticket)

    if expired:
        return True

    if not error_logs:
        print("未发现报错日志。")
        return False

    print(f"发现 {len(error_logs)} 条报错")
    print("=" * 80)
    for i, log in enumerate(error_logs, 1):
        content = log.get("content", "")
        # 打印日志的完整结构（用于调试）
        print(f"\n[报错 {i}]")
        print(f"日志对象的所有键: {list(log.keys())}")
        # 打印除 content 外的所有字段
        for key in log.keys():
            if key != "content":
                print(f"  {key}: {log[key]}")
        # 打印内容长度和预览
        print(f"内容长度: {len(content)} 字符")
        preview = content[:500] if len(content) > 500 else content
        print(f"内容:")
        print(preview)
        if len(content) > 500:
            print(f"... (已截断，完整内容共 {len(content)} 字符)")
            # 如果内容很长，也打印最后 200 字符，看看堆栈结尾
            print(f"\n最后 200 字符:")
            print(content[-200:])
    print("=" * 80)

    print(f"\n调用 Claude 分析中...")
    confirmed = analyze_errors(error_logs)

    if not confirmed:
        print("未发现可直接定位原因的报错，跳过推送。")
        return False

    print(f"\nClaude 分析结果：已确认 {len(confirmed)} 个可直接定位的问题")
    print("=" * 80)
    for i, item in enumerate(confirmed, 1):
        print(f"\n[问题 {i}] {item.get('title', 'N/A')}")
        print(f"  服务：{item.get('service', '未知服务')}")
        if item.get('api'):
            print(f"  接口：{item['api']}")
        print(f"  原因：{item.get('cause', 'N/A')}")
        print(f"  建议：{item.get('suggestion', 'N/A')}")
    print("=" * 80)

    new_items = filter_new(confirmed)
    if not new_items:
        print(f"已确认 {len(confirmed)} 个问题，均已推送过，跳过。")
        return False

    print(f"新增 {len(new_items)} 个问题，推送钉钉...")
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    body_lines = [f"## 【线上报错警告】{len(new_items)} 个已确认问题",
                  f"\n**检测时间：** {now_str}\n\n---\n"]
    for _, item in new_items:
        line = f"**{item['title']}**\n- 服务：{item.get('service', '未知服务')}\n"
        if item.get('api'):
            line += f"- 接口：{item['api']}\n"
        line += f"- 原因：{item['cause']}\n- 建议：{item['suggestion']}"
        body_lines.append(line)
    print("\n" + "\n\n".join(body_lines))

    mark_sent([fp for fp, _ in new_items])
    send_dingtalk(new_items, now_str)
    print("推送完成。")
    return False


if __name__ == "__main__":
    print(f"日志监录启动，每30秒检查一次，Ctrl+C 退出")
    print(f"注意：每次检查都会重新获取 sls_ticket 以确保数据新鲜度")

    # 缓存登录凭证，避免每次都重新登录
    access_token, client_id = None, None

    while True:
        try:
            # 每次都重新获取 sls_ticket（但复用登录凭证）
            if not access_token:
                print("  重新登录...")
                access_token, client_id = _login()

            try:
                prod_url, sls_ticket = _get_sls_token(access_token, client_id)
            except Exception as e:
                print(f"  获取 sls_ticket 失败: {e}，重新登录...")
                access_token, client_id = _login()
                prod_url, sls_ticket = _get_sls_token(access_token, client_id)

            expired = run_once(prod_url, sls_ticket)

            if expired:
                print("  链接已失效，重新登录...")
                access_token, client_id = None, None
                continue

        except Exception as e:
            print(f"[ERROR] {e}")
            access_token, client_id = None, None

        time.sleep(30)
