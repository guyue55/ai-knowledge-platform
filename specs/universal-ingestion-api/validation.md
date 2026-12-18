# 通用推送入库 API 验收用例与反例清单（`validation.md`）

> **对应规格**：[requirements.md](./requirements.md)
> **验收原则**：所有权限、隔离、版本乱序与撤权边界均须以**确定性系统测试**验收（非抽样评测替代），全部用例通过方可宣布 Phase 2 通用入库能力达标。

---

## 1. 公开入口与协议一致性（经 Caddy `/api/*`）

- [ ] 通过公开入口 `POST http://localhost/api/v1/ingest` 推送文档返回 `202` 与 `job_id`（确认不落入 Vite 兜底路由）。
- [ ] `POST /api/v1/ingest/batch` 提交混合有效/过期/非法条目，返回 `207 Multi-Status` 且逐条给出 `accepted` / `skipped_stale` / `rejected`。
- [ ] `GET /api/v1/ingest/jobs/{job_id}`、`PUT /api/v1/ingest/{source_system}/{external_id}/acl`、`DELETE /api/v1/ingest/{source_system}/{external_id}` 均经同一 `/api/v1/ingest` 公开前缀验收通过；重复 `DELETE` 不存在条目仍返回 `200`。

## 2. 同租户多来源写权限隔离

构造同租户内两个独立凭据：**凭据 A**（仅允许 `source_system=tickets_a`、`project_a`、`max_authority_tier=reference`）与 **凭据 B**（仅允许 `source_system=wiki_b`、`project_b`、`max_authority_tier=official`）：

- [ ] **跨来源阻断**：凭据 A 尝试覆盖、删除或改权 `wiki_b` 下条目 → 返回 `403`。
- [ ] **任务隐私**：凭据 A 查询凭据 B 创建的 `job_id` → 返回 `403/404`。
- [ ] **权威提权阻断**：凭据 A 提交 `authority_tier=official` → 返回 `403`。
- [ ] **对象归属校验**：凭据 A 传入属于其他租户或其他项目的 `storage_uri` → 返回 `403`。
- [ ] **Webhook 验签**：篡改正文、过期时间戳（>5 分钟）或重放同一 Nonce → 均返回 `401/403`。

## 3. 乱序、并发与撤权竞争反例

- [ ] **旧 Worker 晚完成**：连续推送 `v1`（慢任务）与 `v2`（快任务）；`v2` 先发布后 `v1` 完成，Worker 最终发布校验发现 `generation` 过期，**拒绝覆盖 `v2`**。
- [ ] **删除先于旧推送到达**：先 `DELETE` 再收到延迟到达的旧 `source_updated_at` 推送 → 返回 `skipped_stale`，已删文档不会复活。
- [ ] **删除后合法重建**：`DELETE` 后推送更新的 `source_updated_at` → 新代次正常建索引，旧墓碑切片不混入。
- [ ] **同时间戳不同内容**：同一 `source_updated_at` 但内容哈希不同 → 依赖服务端递增 `generation` 稳定裁决，不丢失新版本。
- [ ] **撤权先于 Outbox 同步**：收紧 ACL 或删除后、故意延迟 OpenFGA Outbox 消费，立即检索 → PG 账本状态已拦截不可见，不依赖异步同步完成。

## 4. 文件夹子树继承、归属约束与去重边界

- [ ] **子树继承不漏召回**：用户仅获父文件夹 `folder_parent` 的 `viewer` 权限，检索仅挂在子文件夹 `folder_child` 下的文档 → 粗筛覆盖整棵可继承子树且 `BatchCheck` 放行，成功召回；撤回父文件夹权限后立即不可见。
- [ ] **跨项目/跨租户挂接阻断**：尝试将 `project_b` 的 `folder` 挂给 `project_a` 的 `document` 或跨租户设置 `folder.parent` → 数据库复合外键与服务端校验均拒绝。
- [ ] **同项目私密文件夹独立 Chunk**：在同项目两个不同私密文件夹上传完全相同正文 → 各自保留独立可授权 Chunk 引用；删除文件夹 1 文档后，文件夹 2 文档仍正常可查，零串联误删。

## 5. 撤权外延、脱敏覆盖与崩溃恢复

- [ ] **正文之外的撤权**：撤权后验证历史对话引用原文查看、对象存储签名 URL（短 TTL）、在途流式回答与导出接口均不再泄露无权原文。
- [ ] **脱敏全覆盖**：构造标题、正文、`metadata` 与附件均含中文姓名/手机号/密钥的工单，经 `distill` 入库后核查向量库、Langfuse Trace、DLQ 与影子日志均已脱敏，且无结论寒暄工单被 `discard`。
- [ ] **队列与审批崩溃恢复**：模拟 Worker 处理中途崩溃、Valkey 重启或重复投递，验证已返回 `202` 的任务可从 PG 账本重建；模拟 `LangGraph interrupt()` 审核通过回调重复触发，验证正式知识仅发布一次且校验审核人权限与最新内容版本。
