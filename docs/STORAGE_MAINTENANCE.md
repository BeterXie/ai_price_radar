# 生产磁盘维护

## 当前保留策略（v3.9.124）

公开 JSON 快照与 catalog 摘要仅保留最近 24 小时，同时始终保留 `latest.json` 和 `alerts-latest.json` 引用的快照，不论其年龄。这个政策仅适用于公开派生文件，不删除数据库报价历史、文章缓存或备份。超过保留期的旧快照 URL 返回 404；已被客户端缓存的历史内容仍可用到其缓存到期。

运行 `scripts/prune_public_snapshots.py --data-dir apps/web/public/data` 预览。加上 `--lock-file data/crawler/.refresh.lock --apply` 执行清理；与发布器共用锁，锁忙时退出并等待下次执行。当前指针损坏、当前文件缺失或数据目录为符号链接时停止，避免带故障删除。

部署并安装 `deploy/systemd/ai-price-radar-snapshot-retention.service` 与 `.timer` 后，每 15 分钟检查一次过期文件。首次执行必须核对当前快照仍返回 200、正文一致，过期 URL 为 404，并记录磁盘前后占用。主站现有八个 timer 状态恢复后，启用此第九个 timer。后续发布暂停/恢复所有原来 active 的 `ai-price-radar-*.timer`，包括该清理 timer。

## 可选压缩工具

以下工具供另行需要保留旧快照时使用，当前 24 小时清理流程不调用长期压缩归档。

历史公开快照是不可变文件，每份完整 JSON 含重复的商品和报价文字。v3.9.122 支持将历史 `v1/snapshots/ID.json` 无损压缩成 `ID.json.gz`，仍通过原 `/data/v1/snapshots/ID.json` URL 返回原始 JSON。API 分块解压，内存不随文件大小增长；客户端无需声明支持 gzip。ETag 会因磁盘表示变化更新，immutable 缓存语义保持不变。范围请求可以得到完整 200 响应。

先按 QUICK_DEPLOY.md 部署并验证支持 gzip 的 API，才能移除原 JSON。主站读取的当前快照、`latest.json`、catalog 摘要及 alerts 不参与压缩。工具默认保留最近 24 小时；可指定更短窗口，最短一小时。整个操作使用现有刷新锁，逐文件压缩并逐字节核对解压结果，写盘成功后才移除原路径。失败保留原文件，已验证归档可安全续跑。

在生产服务器先预览，再执行：

```text
python3 scripts/archive_public_snapshots.py --data-dir apps/web/public/data --older-than-hours 2
python3 scripts/archive_public_snapshots.py --data-dir apps/web/public/data --older-than-hours 2 --lock-file data/crawler/.refresh.lock --apply
```

先用 `--limit 1` 验证一个旧 URL，确认内容与归档解压结果一致，再继续整批。建议在压缩前暂停采集/发布 timer，等待当前刷新完成；处理后恢复原 timer 状态。工具不会创建调度任务。

需要通过 `export_snapshot.py --allow-historical` 重导出某个已归档快照时，先用 `gzip -dk -- ID.json.gz` 恢复对应 JSON，避免发布器误认为原不可变文件不存在。常规采集只生成新快照，不受影响。应用回滚到 v3.9.121 或更早之前，必须先恢复所有归档的 `.json`；不要在缺少可用磁盘空间时切换到不支持归档的旧 API。

源码回滚包只保存代码和构建产物；排除 `data/`、`backups/`、`.env` 和 `apps/web/public/data`。数据库备份、独立环境备份和公开快照各自保留。删除旧镜像前检查全部容器（包括停止的容器），保留当前镜像及最近的回滚版本；不使用 `docker system prune --volumes`。
