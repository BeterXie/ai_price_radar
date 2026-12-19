# 技能文章静态发布

## 站内视频

「AI 资讯与教程」列表和卡片会复用正文第一张 Markdown 图片作为封面。优先使用 /article-media/ 下的本地图片，其次使用 HTTPS 图片。文章无配图或图片无法加载时，会按内容类型显示本站插画。API 先查询正文开头，再仅对长正文且未找到封面的文章读取全文。无需另设封面字段。

用标准 Markdown 把封面链接到视频，例如 `[![先比，再订 · 60 秒](/article-media/pricememo-60s-v1.webp)](/article-media/pricememo-60s-v1.mp4)`。封面用 16∶9 WebP、JPG 或 PNG，视频用支持快速起播的 MP4。正文只在点击后创建播放器。普通文字链接可用于打开高清版和分镜图。

生产机的 `data/article-media` 以只读方式挂到 Web 的 `public/article-media`，只放允许公开的成品。文件名使用英文字母、数字、连字符或下划线，带版本号，内容更新时换文件名。该目录缓存一年。请在 Web 启动前就位，Next.js 在启动时枚举公开文件。切换后验证封面和分镜图返回 200，MP4 范围请求返回 206，随后再通过文章管理接口更新正文。

## 静态发布与验收

`/skills/[slug]` 使用 Next.js ISR 生成整页 HTML，默认每 60 秒允许后台刷新。正文、元信息、Article/Breadcrumb JSON-LD 均在 HTML 中。列表的筛选和 sitemap 保留动态查询，发布后即时读取最新可见文章。

后台创建、修改、改名、隐藏与删除将待生成的 slug 写入既有 `system_settings` 表，和内容同事务提交。API 的后台循环每 10 秒处理待发布项：通过独立密钥失效文章缓存，再预热页面并校验文章 revision；隐藏/删除必须验证 404。失败保留队列重试，生成过程中再次编辑不会丢弃新任务。无需新增数据库结构。

`CONTENT_REVALIDATE_KEY` 在 API/Web 中配置同一个独立随机密钥，至少 32 字符。`CONTENT_WEB_URL` 指向内部 Web（生产为 `http://172.18.0.4:3000`）。禁止使用外部请求参数决定回调地址。公网 `/api/*` 仍由 Caddy 发往 API，Web 回调仅通过内部地址访问且必须认证。

`GET /api/v1/admin/skill-publications` 查看是否启用、待生成项。`POST /api/v1/admin/skill-publications/rebuild` 将所有可见文章排队，部署 Web 新容器后必须执行并等待队列清空，以生成历史文章的新版本静态缓存。缓存位于 Next 容器可写 `.next` 中；容器重建后通过该步骤重建，不将旧构建的 RSC/脚本缓存复用到新镜像。

内容 GET 不增加浏览数。浏览量通过浏览器 POST `/skills/{slug}/view` 记录；浏览和复制计数均显式保留 `updated_at`，因此未来访问不再污染 sitemap `lastmod`。既有历史时间无法可靠回推，不能伪造修复成发布日期。

共享布局仅缓存公开配置 60 秒，不读取请求 Cookie；深浅主题在渲染前由浏览器读取已有主题 Cookie。登录、复制和演示交互保留客户端行为。ISR 缓存不得包含账户身份或管理内容。

验收必须覆盖实际生产模式：首次生成后为缓存 HIT；正文完整；发布/修改后的 revision 更新；改名旧地址与撤回地址为 404；浏览/复制不改变内容更新时间；API 暂不可用时已生成的正文仍可访问；重建 Web 后历史文章预热完成。
