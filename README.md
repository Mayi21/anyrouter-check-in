# Any Router 多账号自动签到

[![GitHub Actions](https://github.com/millylee/anyrouter-check-in/workflows/PR%20Quality%20Checks/badge.svg)](https://github.com/millylee/anyrouter-check-in/actions)
[![codecov](https://codecov.io/gh/millylee/anyrouter-check-in/branch/main/graph/badge.svg)](https://codecov.io/gh/millylee/anyrouter-check-in)
[![pre-commit.ci status](https://results.pre-commit.ci/badge/github/millylee/anyrouter-check-in/main.svg)](https://results.pre-commit.ci/latest/github/millylee/anyrouter-check-in/main)
[![Python Version](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![License](https://img.shields.io/github/license/millylee/anyrouter-check-in)](LICENSE)

多平台多账号自动签到，理论上支持所有 NewAPI、OneAPI 平台，目前内置支持 Any Router 与 Agent Router，其它可根据文档进行摸索配置。

推荐搭配使用[Auo](https://github.com/millylee/auo)，支持任意 Claude Code Token 切换的工具。

**维护开源不易，如果本项目帮助到了你，请帮忙点个 Star，谢谢!**

用于 Claude Code 中转站 Any Router 网站多账号每日签到，一次 $25，限时注册即送 100 美金，[点击这里注册](https://anyrouter.top/register?aff=gSsN)。业界良心，支持 Claude Sonnet 4.5、GPT-5-Codex、Claude Code 百万上下文（使用 `/model sonnet[1m]` 开启），`gemini-2.5-pro` 模型。

> **关于本 fork**：新版 new-api 的 dashboard 鉴权改用 JWT + Personal Access Token，
> 旧的 `session` cookie 已不参与鉴权，签到接口也从 `/api/user/sign_in` 换成了
> `/api/user/checkin`。本 fork 已把主线切到 **PAT**，并实现了纯 Python 的阿里云 WAF 绕过，
> 因此**不再需要浏览器**，单账号签到约 0.2 秒，CI 全程 30 秒内跑完。

## 功能特性

- ✅ 多平台（兼容 NewAPI 与 OneAPI）
- ✅ 单个/多账号自动签到
- ✅ 智能签到检测：只有当余额真正增加时才视为签到成功
- ✅ 多种机器人通知（可选），支持自定义 Webhook
- ✅ 只在成功签到时发送通知，避免重复通知
- ✅ 绕过 WAF 限制（纯 Python 解阿里云 acw_sc__v2，0.2 秒，无需浏览器）
- ✅ 支持 Personal Access Token（PAT），SSO 账号也能自动签到

## 使用方法

### 1. Fork 本仓库

点击右上角的 "Fork" 按钮，将本仓库 fork 到你的账户。

> **依赖说明**：默认只装 `httpx` + `python-dotenv`，纯 PAT 签到够用。
> 只有需要浏览器登录或 WAF 兜底时才装浏览器依赖：`uv sync --extra browser`。

### 2. 获取账号信息

**推荐方式：Personal Access Token（PAT）**。新版 new-api 的 dashboard 鉴权已经
改成 JWT + Personal Access Token，登录态 cookie（`session`）不再被识别。
PAT 是 `nap_` 开头的长期凭证，纯 HTTP 调用，**不需要浏览器、不需要账号密码**，
SSO 账号（LinuxDO / GitHub / OIDC 等）也能用。

#### 获取 PAT：

1. 浏览器登录 https://anyrouter.top/
2. 进入 控制台 → 个人设置 → 安全（Security）→ **Access Tokens**
3. 新建 token，权限勾选 **Wallet**（签到需要 `wallet:write`），
   有效期可选「永不过期」
4. 复制生成的 `nap_...` 串

> 创建 PAT 时需要一次安全验证：有密码的账号用密码，
> 纯 SSO 账号会在弹窗里再走一次 OAuth。验证只做一次，之后签到不再需要。

#### 备选方式：邮箱密码

没有 PAT 时可以用账号密码登录，但每次运行都要启动浏览器过 WAF 和登录页，
耗时 40-60 秒，且受登录页改版、Turnstile 开关、密码加密开关影响。

#### 兼容方式：旧的 session cookies

`cookies.session` + `api_user` 的配置仍然保留解析逻辑，但新版 new-api 的鉴权链
已经不读这个 cookie，**大概率返回 401**，建议尽快迁移到 PAT。

### 3. 设置 GitHub Environment Secret

1. 在你 fork 的仓库中，点击 "Settings" 选项卡
2. 在左侧菜单中找到 "Environments" -> "New environment"
3. 新建一个名为 `production` 的环境
4. 点击新建的 `production` 环境进入环境配置页
5. 点击 "Add environment secret" 创建 secret：
   - Name: `ANYROUTER_ACCOUNTS`
   - Value: 你的多账号配置数据

### 4. 多账号配置格式

支持单个与多个账号配置，可选 `name` 和 `provider` 字段。

**推荐：PAT 配置（最快，无需浏览器）**

```json
[
  {
    "name": "我的主账号",
    "access_token": "nap_xxxxxxxxxxxxxxxxxxxxxxxx"
  },
  {
    "name": "备用账号",
    "provider": "agentrouter",
    "access_token": "nap_yyyyyyyyyyyyyyyyyyyyyyyy"
  }
]
```

**备选：邮箱密码配置（兼容旧版）**

```json
[
  {
    "name": "我的主账号",
    "email": "account1@example.com",
    "password": "account1_password"
  }
]
```

**字段说明**：

- `access_token`：**推荐**。PAT 串，直接放进请求头 `Authorization: Bearer <token>`
- `email` + `password`：备选的浏览器登录方式，登录成功后会自动获取 cookies 与用户标识
- `cookies`：兼容旧版的 session cookies 登录方式（新版鉴权已不支持，建议迁移）
- `api_user`：仅旧 session cookies 登录时需要，PAT 与邮箱密码登录都可省略
- `provider` (可选)：指定使用的服务商，默认为 `anyrouter`
- `name` (可选)：自定义账号显示名称，用于通知和日志中标识账号

**认证优先级**：`access_token` > `email`+`password` > `cookies`。
只要填了 `access_token`，该账号就完全不走浏览器。

**默认值说明**：

- 如果未提供 `provider` 字段，默认使用 `anyrouter`（向后兼容）
- 如果未提供 `name` 字段，会使用 `Account 1`、`Account 2` 等默认名称
- `anyrouter` 与 `agentrouter` 配置已内置，无需填写

> 仍在使用旧 session cookies 的话：通过 F12 的 Application 面板拿 `session` 的值，
> Network 面板过滤 Fetch/XHR 找到 `New-Api-User` 头（正常 5 位数）作为 `api_user`。
> 这条路在新版 new-api 上已失效，只作兼容保留。

**三种认证方式的实际开销**（单账号，实测）：

| 方式 | 需要浏览器 | 耗时 | 受站点改版影响 |
|---|---|---|---|
| `access_token`（PAT） | ❌ | **≈0.2 秒** | 几乎不受 |
| `email` + `password` | ✅ | 40–60 秒 | 登录页 / Turnstile / 密码加密 |
| `cookies`（旧 session） | ✅ | 40–60 秒 | 已失效 |

### 5. 启用 GitHub Actions

1. 在你的仓库中，点击 "Actions" 选项卡
2. 如果提示启用 Actions，请点击启用
3. 找到 "AnyRouter 自动签到" workflow
4. 点击 "Enable workflow"

### 6. 测试运行

你可以手动触发一次签到来测试：

1. 在 "Actions" 选项卡中，点击 "AnyRouter 自动签到"
2. 点击 "Run workflow" 按钮
3. 确认运行

![运行结果](./assets/check-in.png)

## 执行时间

- 脚本每 6 小时执行一次（1. action 无法准确触发，基本延时 1~1.5h；2. 目前观测到 anyrouter 的签到是每 24h 而不是零点就可签到）
- 你也可以随时手动触发签到
- **单次 workflow 耗时**：PAT 场景下约 20–40 秒（不含 apt / 浏览器安装，纯 `uv sync` + 签到）

## 注意事项

- 请确保每个账号的 `access_token`（PAT）是正确的，且权限包含 **Wallet**
- 可以在 Actions 页面查看详细的运行日志
- 支持部分账号失败，只要有账号成功签到，整个任务就不会失败
- 报 `401 AUTH_UNAUTHORIZED` 说明 PAT 失效或被撤销，重新创建即可；
  报 `403 ACCESS_TOKEN_SCOPE_DENIED` 说明 PAT 少了 `wallet:write` 权限
- 请求 200，但出现 Error 1040（08004）：Too many connections，官方数据库问题，目前已修复，但遇到几次了，详见 [#7](https://github.com/millylee/anyrouter-check-in/issues/7)

## 配置示例

### 基础配置（推荐：PAT）

假设你有两个账号需要签到，不指定 provider 时默认使用 anyrouter：

```json
[
  {
    "name": "主账号",
    "access_token": "nap_xxxxxxxxxxxxxxxxxxxxxxxx"
  },
  {
    "name": "备用账号",
    "access_token": "nap_yyyyyyyyyyyyyyyyyyyyyyyy"
  }
]
```

> 旧版用 `cookies.session` + `api_user` 的写法仍可解析，但新版 new-api 已不再
> 接受 session cookie 鉴权，请尽早换到 `access_token`。

### 多服务商配置

如果你需要同时使用多个服务商（如 anyrouter 和 agentrouter）：

```json
[
  {
    "name": "AnyRouter 主账号",
    "provider": "anyrouter",
    "access_token": "nap_xxxxxxxxxxxxxxxxxxxxxxxx"
  },
  {
    "name": "AgentRouter 备用",
    "provider": "agentrouter",
    "access_token": "nap_yyyyyyyyyyyyyyyyyyyyyyyy"
  }
]
```

## 自定义 Provider 配置（可选）

默认情况下，`anyrouter`、`agentrouter` 已内置配置，无需额外设置。如果你需要使用其他服务商，可以通过环境变量 `PROVIDERS` 配置：

### 基础配置（仅域名）

大多数情况下，只需提供 `domain` 即可，其他路径会自动使用默认值：

```json
{
  "customrouter": {
    "domain": "https://custom.example.com"
  }
}
```

### 完整配置（自定义路径）

如果服务商使用了不同的 API 路径、请求头或需要 WAF 绕过，可以额外指定：

```json
{
  "customrouter": {
    "domain": "https://custom.example.com",
    "login_path": "/auth/login",
    "sign_in_path": "/api/checkin",
    "user_info_path": "/api/profile",
    "api_user_key": "New-Api-User",
    "bypass_method": "waf_cookies",
    "waf_cookie_names": ["acw_tc", "cdn_sec_tc", "acw_sc__v2"]
  }
}
```

**关于 `bypass_method`**：

- 不设置或设置为 `null`：直接使用用户提供的 cookies 进行请求（适合无 WAF 保护的网站）
- 设置为 `"waf_cookies"`：需要先拿到 WAF cookies 再请求（适合有 WAF 保护的网站）。
  获取方式**优先用纯 HTTP 解 `acw_sc__v2`**（约 0.2 秒，不需要浏览器）；
  解不出或缺少必需 cookie 时才回落到 CloakBrowser 浏览器方案。
  浏览器兜底需要额外依赖：`uv sync --extra browser`。

> 注：`anyrouter` 和 `agentrouter` 已内置默认配置，无需在 `PROVIDERS` 中配置

### 在 GitHub Actions 中配置

1. 进入你的仓库 Settings -> Environments -> production
2. 添加新的 secret：
   - Name: `PROVIDERS`
   - Value: 你的 provider 配置（JSON 格式）

**字段说明**：

- `domain` (必需)：服务商的域名
- `login_path` (可选)：登录页面路径，默认为 `/login`（仅在 `bypass_method` 为 `"waf_cookies"` 时使用）
- `sign_in_path` (可选)：签到 API 路径，默认为 `/api/user/checkin`（旧版 new-api 为 `/api/user/sign_in`）
- `user_info_path` (可选)：用户信息 API 路径，默认为 `/api/user/self`
- `api_user_key` (可选)：API 用户标识请求头名称，默认为 `new-api-user`
- `bypass_method` (可选)：WAF 绕过方法
  - `"waf_cookies"`：先获取 WAF cookies 再执行签到。优先纯 Python 解 `acw_sc__v2`，
    失败时才回落 CloakBrowser（需 `uv sync --extra browser`）
  - 不设置或 `null`：直接使用用户 cookies 执行签到（适合无 WAF 保护的网站）
- `waf_cookie_names` (可选)：绕过 WAF 所需 cookie 的名称列表，`bypass_method` 为 `waf_cookies` 时必须设置

**配置示例**（完整）：

```json
{
  "customrouter": {
    "domain": "https://custom.example.com",
    "login_path": "/auth/login",
    "sign_in_path": "/api/checkin",
    "user_info_path": "/api/profile",
    "api_user_key": "x-user-id",
    "bypass_method": "waf_cookies"
  }
}
```

**内置配置说明**：

- `anyrouter`：
  - `bypass_method: "waf_cookies"`（需要先获取 WAF cookies，然后执行签到）
  - `sign_in_path: "/api/user/checkin"`
- `agentrouter`：
  - `bypass_method: "waf_cookies"`（需要获取 `acw_tc`）
  - `sign_in_path: null`（查询用户信息时自动签到）
  - `use_proxy: true`

**重要提示**：

- `PROVIDERS` 是可选的，不配置则使用内置的 `anyrouter` 和 `agentrouter`
- 自定义的 provider 配置会覆盖同名的默认配置

## jiubanai 网站签到配置（可选）

脚本支持 jiubanai 网站（gy.jiubanai.com）的自动签到功能，这是一个可选配置，不影响其他网站的签到功能。

### 配置步骤

1. 进入你的仓库 Settings -> Environments -> production
2. 添加新的 secret：
   - Name: `JIUBANAI_ACCOUNTS`
   - Value: 你的 jiubanai 账号配置（JSON 格式）

### 配置格式

支持单个或多个账号配置，`cookies` 字段支持两种格式：

**格式 1 - 字典格式（推荐）**：
```json
[
  {
    "cookies": {
      "session": "xxx",
      "token": "yyy"
    },
    "veloera_user": "12345"
  }
]
```

**格式 2 - 字符串格式**：
```json
[
  {
    "cookies": "session=xxx; token=yyy; other=zzz",
    "veloera_user": "12345"
  }
]
```

**字段说明**：
- `cookies` (必需)：Cookie 数据，支持两种格式
  - 字典格式：`{"key": "value", ...}`
  - 字符串格式：`"key1=value1; key2=value2"`
- `veloera_user` (必需)：veloera-user 标识，用于请求头验证
- `name`：不支持自定义，账号名称固定为 `jiubanai Account 1`、`jiubanai Account 2` 等

### 获取配置信息

#### 获取 Cookie：
1. 打开浏览器，访问 https://gy.jiubanai.com/
2. 登录你的账户
3. 打开开发者工具 (F12)
4. 切换到 "Network" 选项卡
5. 刷新页面或执行任意操作
6. 找到任意请求，在请求头中复制完整的 Cookie 值

#### 获取 veloera_user：
1. 在 "Network" 选项卡中
2. 找到发往 jiubanai 的请求
3. 查看请求头中的 `veloera-user` 字段值
4. 复制该值作为配置中的 `veloera_user`

### 通知说明

- jiubanai 网站签到总是会发送通知（无论成功或失败）
- 签到成功时，通知内容包含：
  - 签到结果消息
  - 获得的 Quota
- 失败时会显示具体的错误信息

## 包子网站签到配置（可选）

脚本支持包子网站（lucky.5202030.xyz）的自动抽奖签到功能，这是一个可选配置，不影响其他网站的签到功能。

### 配置步骤

1. 进入你的仓库 Settings -> Environments -> production
2. 添加新的 secret：
   - Name: `BAOZI_ACCOUNTS`
   - Value: 你的包子账号配置（JSON 格式）

### 配置格式

支持单个或多个账号配置：

```json
[
  {
    "cookies": "完整的 Cookie 字符串",
    "name": "我的包子账号"
  }
]
```

**字段说明**：
- `cookies` (必需)：完整的 Cookie 字符串，包含登录凭证信息
- `name` (可选)：自定义账号显示名称，用于通知和日志中标识账号

### 获取 Cookie

1. 打开浏览器，访问 https://lucky.5202030.xyz/
2. 登录你的账户
3. 打开开发者工具 (F12)
4. 切换到 "Network" 选项卡
5. 刷新页面或执行任意操作
6. 找到任意请求，在请求头中复制完整的 Cookie 值

### 通知说明

- 包子网站签到总是会发送通知（无论成功或失败）
- 签到成功时，通知内容包含：
  - 抽奖结果消息
  - 获得的额度（quota）
  - 当前账户余额（current_balance）
  - 兑换码（redemption_code）
- 重复签到时，会提示"今天已经抽过奖了，明天再来吧！"

## 代理配置（可选）

内置的 `agentrouter` 默认 `use_proxy: true`。如果你的运行环境访问该平台不稳定，可以在 GitHub Actions 中配置 mihomo 订阅代理。

在仓库 Settings -> Environments -> production -> Environment secrets 中添加：

- `PROXY_SUBSCRIPTION_URL`：Clash/Mihomo 订阅链接。设置后，workflow 会运行 `scripts/setup_mihomo_proxy.sh`，启动本地代理并写入 `CHECKIN_PROXY_URL`。

本地运行时也可以直接使用已有代理：

```bash
CHECKIN_PROXY_URL=http://127.0.0.1:7890
PROVIDERS={"agentrouter":{"use_proxy":true}}
```

如果使用订阅脚本，默认会用 `https://www.google.com/generate_204` 测试代理连通性；也可以通过 `PROXY_TEST_URL` 覆盖。

## 开启通知

脚本支持多种通知方式，可以通过配置以下环境变量开启，如果 `webhook` 有要求安全设置，例如钉钉，可以在新建机器人时选择自定义关键词，填写 `AnyRouter`。

### 邮箱通知(STMP)

- `EMAIL_USER`: 发件人邮箱地址/STMP 登录地址
- `EMAIL_PASS`: 发件人邮箱密码/授权码
- `EMAIL_SENDER`: 邮件显示的发件人地址(可选，默认: EMAIL_USER)
- `CUSTOM_SMTP_SERVER`: 自定义发件人 SMTP 服务器(可选)
- `EMAIL_TO`: 收件人邮箱地址

### 钉钉机器人

- `DINGDING_WEBHOOK`: 钉钉机器人的 Webhook 地址

### 飞书机器人

- `FEISHU_WEBHOOK`: 飞书机器人的 Webhook 地址

### 企业微信机器人

- `WEIXIN_WEBHOOK`: 企业微信机器人的 Webhook 地址

### PushPlus 推送

- `PUSHPLUS_TOKEN`: PushPlus 的 Token

### Server 酱

- `SERVERPUSHKEY`: Server 酱的 SendKey

### Telegram Bot

- `TELEGRAM_BOT_TOKEN`: Telegram Bot 的 Token
- `TELEGRAM_CHAT_ID`: Telegram Chat ID

### Gotify 推送

- `GOTIFY_URL`: Gotify 服务的 URL 地址（例如: https://your-gotify-server/message）
- `GOTIFY_TOKEN`: Gotify 应用的访问令牌
- `GOTIFY_PRIORITY`: Gotify 消息优先级 (1-10, 默认为 9)

### Bark 推送

- `BARK_KEY`: Bark 应用的 Key（APP 打开时即可看到）
- `BARK_SERVER`: 自建 Bark 服务器地址 (可选，默认: https://api.day.app)

### 自定义 Webhook 通知
- `WEBHOOK_URL`: Webhook 接收地址
- `WEBHOOK_HEADERS`: 可选的 HTTP 请求头，JSON 格式字符串，例如：`{"Authorization": "Bearer token", "Content-Type": "application/json"}`

Webhook 发送的 JSON 数据格式：
```json
{
  "title": "AnyRouter Check-in Results",
  "content": "签到结果详情内容",
  "timestamp": "GitHub_RUN_ID"
}
```

配置步骤：

1. 在仓库的 Settings -> Environments -> production -> Environment secrets 中添加上述环境变量
2. 每个通知方式都是独立的，可以只配置你需要的推送方式
3. 如果某个通知方式配置不正确或未配置，脚本会自动跳过该通知方式

## 故障排除

如果签到失败，请按错误码排查：

| 现象 | 原因 | 处理 |
|---|---|---|
| `401 AUTH_UNAUTHORIZED` | PAT 失效、被撤销，或填错了 | 重新创建 Access Token |
| `403 ACCESS_TOKEN_SCOPE_DENIED` | PAT 缺少 `wallet:write` 权限 | 编辑 token，补上 Wallet 权限 |
| `403 AUTH_SESSION_REQUIRED` | 用 PAT 访问了必须浏览器会话的接口 | 正常现象，签到不需要这些接口 |
| 返回 HTML 且含 `var arg1=` | WAF 挑战没解开 | 纯 HTTP 解法失效，检查日志是否回落到浏览器 |
| `Unable to get WAF cookies` | WAF 解法与浏览器兜底都失败 | 确认已 `uv sync --extra browser` |
| `ERROR: Account N must have one of: ...` | 账号配置里这三项一个都没填 | 至少填 `access_token` |

其它情况查看 Actions 运行日志，或本地 `uv run checkin.py` 复现。

## 本地开发环境设置

如果你需要在本地测试或开发，请按照以下步骤设置：

```bash
# 安装开发依赖（默认不含浏览器，纯 PAT 签到足够）
uv sync --dev

# 需要浏览器登录或 WAF 兜底时，再额外安装：
# uv sync --dev --extra browser
# uv run python -m cloakbrowser install
# 如需使用本地浏览器，可设置 CLOAKBROWSER_BINARY_PATH=/path/to/browser

# 创建 .env 文件并配置（注意：JSON 必须是单行格式）
# 示例：
# ANYROUTER_ACCOUNTS=[{"name":"账号1","access_token":"nap_xxxxxxxxxxxxxxxxxxxxxxxx"}]
# PROVIDERS={"agentrouter":{"domain":"https://agentrouter.org"}}
# PROXY_SUBSCRIPTION_URL=https://example.com/sub?token=xxx
# CHECKIN_PROXY_URL=http://127.0.0.1:7890

# 运行签到脚本
uv run checkin.py
```

## 测试

```bash
uv sync --dev

# 大多数测试不需要浏览器；只有 test_browser_settings 相关用例才依赖 cloakbrowser，
# 需要时用 uv sync --dev --extra browser（或设置 CLOAKBROWSER_BINARY_PATH）

# 运行测试
uv run pytest tests/

# 查看测试覆盖率
uv run pytest tests/ --cov=. --cov-report=html
```

## 贡献指南

欢迎贡献代码！在提交 Pull Request 之前，请阅读[贡献指南](CONTRIBUTING.md)。

### 代码质量

本项目使用以下工具确保代码质量：

- **Ruff**: 代码风格检查和格式化
- **MyPy**: 静态类型检查
- **Bandit**: 安全漏洞扫描
- **Pytest**: 自动化测试
- **pre-commit**: Git 提交前自动检查

所有 Pull Request 会自动运行以下检查：

- ✅ 代码风格检查（Ruff Lint & Format）
- ✅ 类型检查（MyPy）
- ✅ 安全扫描（Bandit）
- ✅ 测试运行（Pytest）
- ✅ 测试覆盖率报告（Codecov）

### 本地开发

```bash
# 安装开发依赖
uv sync --dev

# 安装 pre-commit 钩子
uv run pre-commit install

# 运行代码检查
uv run ruff check .
uv run ruff format .
uv run mypy .
uv run bandit -r . -c pyproject.toml

# 运行测试
uv run pytest tests/ --cov=.
```

## 免责声明

本脚本仅用于学习和研究目的，使用前请确保遵守相关网站的使用条款.
