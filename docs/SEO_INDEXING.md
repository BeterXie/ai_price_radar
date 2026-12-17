# SEO 收录与 AI 引荐监测

本项目的页面、站点地图和结构化数据由 Web 应用生成；Bing Webmaster Tools、IndexNow、百度搜索资源平台和 GA4 需要站点所有者在部署环境中提供验证 token、提交 token 或测量 ID。它们只能发送通知或记录来源，不能保证抓取、收录或 AI 摘要出现的时间。

## 站点验证 token

Web 应用支持通过运行时环境变量输出搜索引擎验证 meta 标签：

- `BING_SITE_VERIFICATION`：Bing Webmaster 的 `msvalidate.01` token；
- `BAIDU_SITE_VERIFICATION`：百度搜索资源平台的 `baidu-site-verification` token。

把 token 写入生产 Web 容器的 `.env` 后重新启动 Web 服务，再打开首页源代码确认对应的 `<meta>` 标签存在。token 不要提交到 Git，也不要写入客户端构建参数。

## IndexNow

主站生产环境在 `.env` 中配置 `INDEXNOW_KEY`，使用 8 到 128 位英文字母、数字或连字符，可用 UUID 生成。生产 Compose 把同一个值传给 API 和 Web。Web 以 UTF-8 纯文本提供 `/indexnow-key.txt`，未配置或格式错误时返回 404。改动 key 后同时重建两个容器，等公网缓存更新。无需 Bing Webmaster 账号密钥。

当 `APP_ENV=production`、`PUBLIC_SITE_URL=https://ai.pricememo.cn` 且 key 有效时，API 每轮间隔 60 秒读取主站的 [动态站点地图](https://ai.pricememo.cn/sitemap.xml)。首次确认有商品、店铺、技能和周报详情后，只记下已存在的地址。后续每轮最多校验 20 个新增地址，要求同域、HTTP 200、规范地址一致且允许索引。新增的技能、文章、店铺、商品、来源页、周报及新加入站点地图的静态页都由同一流程处理。只改变价格、库存或 lastmod 不会重推，已知地址从清单移除后再次出现也不重推。持续时间短于一次轮询的临时页面可能不会被发现。

提交前比对公开验证文件与配置，向 `https://www.bing.com/indexnow` 发送带 `keyLocation` 的 JSON。HTTP 200 表示已接收，202 表示已接收并等待验证。失败的公开地址保留重试，限流时遵守 Retry-After。可查阅 [Bing 接入说明](https://www.bing.com/indexnow/getstarted) 与 [IndexNow 协议](https://www.indexnow.org/documentation)。

在主站查看 API 日志中的 `IndexNow` 记录。首次启动检查清单数量，新页面发布后检查 HTTP 响应和对应 URL。也可以在生产 API 容器的 Python 环境中只读检查状态。状态保存在既有 `system_settings` 表中，重启不丢失，无需清空或重建。

```python
import json
from app.database import SessionLocal
from app.models import SystemSetting
from app.services.indexnow import STATE_KEY

with SessionLocal() as db:
    row = db.get(SystemSetting, STATE_KEY)
    state = json.loads(row.value) if row else {}
    print("known", len(state.get("known", [])), "pending", len(state.get("pending", {})))
    print("last submission", state.get("last_submission"), "pause until", state.get("pause_until"))
```

### 手动补交

仅在需要单独补交通知时使用已有 PowerShell 7 脚本。避免重复提交自动任务已接收的地址，也不要提交站点地图本身。

```powershell
$changed = @(
  "https://ai.pricememo.cn/",
  "https://ai.pricememo.cn/products/claude-pro",
  "https://ai.pricememo.cn/sources/16688"
)
pwsh -File .\scripts\submit-indexnow.ps1 -Url $changed
```

只提交已部署且可返回 200 的 URL；通知被接受不等于 URL 已被抓取或收录。

## Bing Webmaster Tools

在已验证的 Bing Webmaster 属性中提交 `https://ai.pricememo.cn/sitemap.xml`。若使用 API，将 `BING_WEBMASTER_API_KEY` 配置在本机环境中，然后运行：

```powershell
pwsh -File .\scripts\submit-bing-sitemap.ps1
```

脚本只提交站点地图，不会登录、修改站点设置或替代属性验证。

建议顺序：先在 Bing Webmaster Tools 验证 `https://ai.pricememo.cn`，再提交 `https://ai.pricememo.cn/sitemap.xml`；站点验证 token 可以通过 `BING_SITE_VERIFICATION` 自动放入页面。

## 百度搜索资源平台

在百度搜索资源平台添加并验证 `https://ai.pricememo.cn`。验证 token 可以通过 `BAIDU_SITE_VERIFICATION` 自动放入页面；百度的主动推送 token 只保存在本机或 CI 环境，不进入 Web 容器：

如果百度后台要求文件验证，当前文件材料保存在本机 `seo/baidu_verify_codeva-27l7NEdkV0.html`，并已在 `docs/QUICK_DEPLOY.md` 固定为每次发布时单独上传到 Web 镜像的 `public` 根目录。它被 `.gitignore` 排除，不应提交到 GitHub。

```powershell
$changed = @(
  "https://ai.pricememo.cn/",
  "https://ai.pricememo.cn/products/chatgpt-plus",
  "https://ai.pricememo.cn/sources/16688"
)
pwsh -File .\scripts\submit-baidu-urls.ps1 -Url $changed
```

脚本只接受本站 HTTPS URL，并把 URL 作为纯文本提交到百度主动推送接口（只提交新发布或实际变更的内容页，不要把 `/sitemap.xml` 当作普通链接消耗每日配额）。接口返回“成功”只代表百度接受了推送请求，不代表 URL 已经抓取或收录。

## GA4 AI 引荐

配置 `NEXT_PUBLIC_GA_MEASUREMENT_ID` 后，应用会记录不含查询参数的页面路径，并在首次进入页面的外部 referrer 命中 `ai`、`chatgpt`、`claude`、`bard`、`gemini`、`perplexity`、`copilot` 或 `poe` 时发送 `ai_referral` 事件。事件参数为：

- `ai_referral_source`：外部 referrer 主机名；
- `ai_referral_term`：命中的分类词；
- `ai_referral_path`：外部 referrer 路径，不含查询参数；
- `referral_medium`：固定为 `referral`。

在 GA4 管理后台为 `ai_referral_source` 和 `ai_referral_term` 建立事件级自定义维度，然后在探索中筛选事件名 `ai_referral`，按日期、来源主机名和落地页路径观察趋势。GA4 的默认流量归因仍以实际 referrer、UTM 和平台规则为准；如果 AI 平台隐藏或改写 referrer，需要在链接侧补充 UTM 才能完整识别。
