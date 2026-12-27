# duan-feed

用于给 [阿段笔记 · 段永平知识库](https://duan-kb.cloud.run) 提供雪球 `@大道无形我有型`（UID `1247347556`）**最新发言** JSON 数据源的公开仓库。

因为主站仓库 `0xtronzheng/aduan` 为私有仓库，且 Cloud Run Starter Tier 不存放第三方密钥，这里单独拆出公开的只读数据仓库，只保存公开的发言摘要 `latest.json`。

## 配置步骤

1. **获取雪球 Cookie**：
   - 浏览器打开并登录 [https://xueqiu.com/u/1247347556](https://xueqiu.com/u/1247347556)。
   - 按 `F12` 打开开发者工具 → **Network（网络）** → 刷新页面 → 随意点击一条 `xueqiu.com` 的请求（如 `user_timeline.json`）。
   - 在 **Request Headers** 中复制完整的 `Cookie` 值（至少包含 `xq_a_token=...`）。
2. **写入 GitHub Actions Secret**：
   - 打开本仓库 **Settings → Secrets and variables → Actions**（`https://github.com/0xtronzheng/duan-feed/settings/secrets/actions`）。
   - 点击 **New repository secret**：
     - Name: `XUEQIU_COOKIE`
     - Secret: 粘贴刚才复制的 `Cookie`
3. **手动触发首次同步**：
   - 打开 **Actions → Sync Xueqiu Latest Posts → Run workflow**。
   - 之后会每 6 小时自动运行一次（UTC `17 */6 * * *`）；主站 `/api/latest` 带 10 分钟内存缓存，会自动拉取最新内容。

## 本地测试

```bash
XUEQIU_COOKIE="xq_a_token=..." python3 scripts/sync_xueqiu.py --output latest.json --max-items 20
```

## Cookie 过期处理

如果 Actions 运行日志提示 `HTTP 403` / `non-JSON response` / `XUEQIU_COOKIE is likely invalid or expired`，重新按上述步骤更新 `XUEQIU_COOKIE` 即可；同步中断期间主站会自动回退到旧缓存或内置快照，不会影响访问。
