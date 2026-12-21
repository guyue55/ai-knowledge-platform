# 通用工程避坑、UI/Web 体验与全栈开发复用清单

> **定位**：AI 与工程师通用的**问题定位与防回归手册**。来源于 `ai-knowledge-platform`（`2026-12-18`～`2026-12-21`，`2354e86` → `v0.1.16` `ab718ea`，全量 262 次提交、`fix/style/perf/ci/refactor` 100% 覆盖）。
> **使用方式**：先查下方「症状速查表」定位编号 → 精读对应章节 → 严格遵守「禁止项」与「必做解法」。
> **配套规范**：[ai-native-github-repo-standard.md](./ai-native-github-repo-standard.md)

---

## 0. 症状速查表（AI 快速路由）

| 遇到什么问题 / 关键词 | 跳转编号 | 一句话核心解法 |
| :--- | :--- | :--- |
| 切 Tab / 切分类整页左右偏移、跳动 | `UI-01` | `html { scrollbar-gutter: stable; }` |
| 切页主内容区宽窄跳动 | `UI-02` | 全站统一 `max-w-[1440px]` |
| 切库 / 刷新表格塌缩闪烁、目录树残留 | `UI-03` | 保留占位高度 + 隔离残留 + `AbortController` |
| **垂直滚动太长**、下方板块被挤出视口 | `UI-04` | 同卡分 Tab + 视口锁定 + 容器内滚 + `sticky` 表头 |
| 空间浏览与筛选操作割裂 | `UI-05` | 左右分栏（左空间/目录树，右内容区） |
| **菜单导航栏收缩**跳动、图标瞬移、重复按钮 | `UI-06` | 固定 `px-2.5` + 只过渡 `width` + 文字 `opacity-0` 渐隐 |
| **下拉框 / 列表箭头变形**、双箭头、文字贴顶 | `UI-07` | 5 项禁用原生箭头 + `@layer base` 外锁 `pr`/`appearance` + `inline-flex` |
| 长列表滚不动、难跳页 | `UI-08` | 统一 `TablePagination.tsx` + `paginationItems.ts` |
| 滚动条粗重挤占空间、「操作」表头被裁切 | `UI-09` | `.kb-thin-scroll` + 末列 `pr-3` |
| `1280px` 表头竖排换行、窄屏挤压/裁剪 | `UI-10` | `table-fixed` + `<colgroup>` + `min-w-[680px]` + 窄屏隐藏次要列 |
| 筛选后 Tab 角标归零 / 「加载更多」卡死 | `UI-11` | 独立未筛选角标总数 + 切筛选重置 `setLoadingMore(false)` |
| **登录失效快**、并发 401、部分接口未续期 | `AUTH-01` | 会话续航/RT 轮换 + 全局 `fetchWithAuth` 单飞 401 续期 |
| 第三方登录页 CSS 不生效 / 双箭头 / 多余语言框 | `AUTH-02` | CSS 文件名带版本号绕 30 天缓存 + 单语站隐藏语言下拉 |
| 已禁用成员持旧 JWT 仍能调用接口 | `AUTH-03` | 后端运行时拦截返回 `403` + 先 Keycloak 后 OpenFGA 再 PG |
| macOS `TS1261` + Vite 404 白屏 | `FE-01` | 禁同目录仅靠大小写区分文件名，改名后重启 Vite |
| Bash 中文全角冒号报错（`$VAR：`） | `FE-02` | 必须写 `${VAR}：` |
| 导出压缩包偶发下载失败 | `UI-12` | `setTimeout(() => URL.revokeObjectURL(url), 1000)` |
| 导出 / SQL 报 `HTTP 500` | `DB-01` | 端到端实测防列名漂移（如 `chunk_index` vs `ordinal`） |
| 官方 `postgres` 镜像加 `USER` 后启动失败 | `OPS-01` | 禁盲加 `USER`，保留 `gosu` 冷启动初始化降权 |
| `uv.lock` 版本替换误改第三方依赖 | `CI-01` | 按本地包 `name = "..."` 精准替换，禁全局替换 |
| Release 后未触发下游工作流 / Immutable 失败 | `CI-02` | `workflow_call` 串联 + `Draft → 上传资产 → Publish` |

---

## 1. UI / 布局 / 导航 / 箭头 / 表格与交互（`UI-*`）

### 1.1 布局稳定性、分栏、分 Tab 与垂直滚动

| ID | 症状 / 触发场景 | 根因 | 必做做法 / 禁用反模式 | 证据 |
| :--- | :--- | :--- | :--- | :--- |
| `UI-01` | 切换分类 / Tab 整页左右偏移 | 内容高度变化引发纵向滚动条闪现 | `html { scrollbar-gutter: stable; }` | `74cb97e` |
| `UI-02` | 切页时主内容区宽窄跳动 | 各页最大宽度不一致 | 全站统一 `max-w-[1440px]`，子页签容器宽度一致 | `e1a3960`、`a91fcd1` |
| `UI-03` | 切知识库 / 刷新列表表格塌缩闪烁、目录树残留 | 请求开始即清空旧数组 | 保留占位高度/旧态过渡，隔离目录树残留，配请求取消 | `a4c879e`、`54bbdd4` |
| `UI-04` | **垂直滚动太长**，上下堆叠导致下方板块被挤出视口 | 单栏堆叠无高度约束 | **同卡分 Tab** 切换 + 桌面端视口锁定（`lg:h-[calc(100dvh-...)]`）+ 容器内独立滚动 + `sticky` 吸顶表头 | `2a7fcc0`、`e27a401` |
| `UI-05` | 空间浏览、目录树与内容筛选操作割裂 | 单栏塞入所有元素 | 重构为**左右分栏**（左空间/纵向目录树，右内容区） | `e8ecec2`、`95ca2af` |

### 1.2 菜单导航栏收缩防跳动（`UI-06`）

- **禁止（会导致图标瞬移 / 行高抖动）**：收起时卸载文字（`!collapsed && <span>`）、在 `justify-center px-0` 与 `gap-2.5 px-2.5` 间切换、使用 `transition-all`、在顶栏和侧栏放重复折叠按钮。
- **必做模板**（已验证于 `AppShell.tsx`：`67fdb69` → `4315bd6` → `2c16618`）：
  - 容器：固定外边距 `px-2.5`，只过渡宽度 `transition-[width] duration-200 ease-out`（`w-[224px]` ↔ `w-[56px]`）+ `overflow-x-hidden`。
  - 行高与图标：头 `h-8`、分组 `h-5`、菜单项 `h-9` 固定；图标左对齐 `shrink-0`（始终 `px-2.5 gap-2.5`）。
  - 文字渐隐：用 `whitespace-nowrap transition-opacity duration-150`（收起态 `opacity-0 pointer-events-none`）；分组标题原地淡出为 `absolute left-2 right-2 h-px` 细分隔线。
  - 交互细节：折叠按钮唯一收拢于侧栏顶部右侧，支持 `⌘B / Ctrl+B`、`localStorage` 记忆、收起态 `title` 提示；移动端独立抽屉导航（`00126a0`）。

### 1.3 下拉框 / 列表箭头变形、双箭头与文字贴顶（`UI-07`）

- **演化与根因**（`b66feb3` → `6afbe79` → `f34e713` → `2476002` → `0bd033a` → `566af9f`）：
  1. 只写 `appearance: none` 仍会被 Edge `::-ms-expand` 或 Chrome 新版 `::picker-icon` 渲染出**双箭头**。
  2. Tailwind v4 下，工具类（`pr-2`/`px-2`）会覆盖 `@layer base` 的 `padding-right` 与 `appearance`，导致文字遮挡箭头或变形。
  3. 固定高度后未用 `inline-flex` 居中，文字**贴顶**；长标题未省略撑破顶栏（`80e56cb`）。
- **黄金 CSS 片段（直接复用）**：

```css
@layer base {
  select {
    display: inline-flex;
    align-items: center;
    min-height: 2rem;
    padding: 0 0 0 0.75rem;
    line-height: 1.25rem;
    vertical-align: middle;
    appearance: none;
    -webkit-appearance: none;
    -moz-appearance: none;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%2364748b' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
    background-repeat: no-repeat;
    background-position: right 0.7rem center;
    background-size: 0.95rem 0.95rem;
  }
  select::-ms-expand,
  select::picker-icon { display: none; }
}

/* 必须放在 @layer base 之外，防止被 Tailwind 工具类覆盖 */
select {
  appearance: none;
  -webkit-appearance: none;
  -moz-appearance: none;
  padding-right: 2.25rem;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
```

- 顶栏/工具栏 `<select>` 与按钮统一等高 `h-8` 或 `h-9`（`2937139`、`3d74ed5`、`0bd033a`）。

### 1.4 表格、滚动条、分页与响应式

| ID | 症状 / 触发场景 | 根因 | 必做做法 | 证据 |
| :--- | :--- | :--- | :--- | :--- |
| `UI-08` | 长列表滚不动、无法跳页 | 缺统一分页组件 | 抽离 `TablePagination.tsx` + 纯函数 `paginationItems.ts`（`buildPageItems`） | `e27a401` |
| `UI-09` | 原生滚动条粗重挤占空间，「操作」表头裁切/不齐 | 滚动条占宽 + 末列缺右内边距 | `.kb-thin-scroll` 细滚动条 + 末列 `pr-3` + 显式列宽对齐 | `dcd6f48` |
| `UI-10` | `1280px` 表头竖排换行、时间列截断、窄屏挤压/裁剪 | 列宽未固定 + 缺最小宽 + 全列硬塞窄屏 | `table-fixed` + `<colgroup>` + `min-w-[680px]` + 窄屏（`390×844`）隐藏次要列并防误选隐藏计数 | `8054b9c`、`b78dc75`、`c548733`、`32e6c04` |
| `UI-11` | 筛选后 Tab 角标归零 / 「加载更多」永久 loading / 空页竞态 | 复用筛选后长度；切筛选漏重置状态；缺取消 | 独立未筛选角标总数；切筛选同步 `setLoadingMore(false)`；游标分页 + 空页处理 + `AbortController`；新建文档后刷新目录分页与未分类统计 | `32e6c04`、`3f0cfe7`、`698cbec`、`de981f5`、`9e13df8`、`82bc0fa` |

### 1.5 弹窗、草稿、提示、可视化与信息架构

| ID | 规则 / 场景 | 必做做法 / 禁用反模式 | 证据 |
| :--- | :--- | :--- | :--- |
| `UI-12` | Blob 文件导出 | `a.click()` 后必须 `window.setTimeout(() => URL.revokeObjectURL(url), 1000)`，禁同步 revoke | `b172159` |
| `UI-13` | 二次确认与弹窗交互 | 用统一 `ConfirmDialog` 替换全站 `window.confirm`（6 处）；失败提示迁入弹窗内部；支持 `Esc` 关闭 | `c96ae8c`、`8478cca` |
| `UI-14` | 弹窗草稿与上下文同步 | 区分「未水合」与「主动清空」，防 `sessionStorage` 草稿首帧误清；打开导入弹窗默认跟随左侧选中空间/目录 | `060d67b`、`c90b32c` |
| `UI-15` | 表单防误填与防误触发 | 加宽用户名输入、**清空凭据默认来源**防误提交样例值；阻止未保存模型草稿触发索引重建 | `2476002`、`2061756`、`847e670` |
| `UI-16` | 会话重置与提示位置 | **清空对话必须重置会话 ID**（防续接旧会话）；支持删除当前会话与防刷新丢失；401 提示条置顶防挤压裁剪 | `86467a5`、`00126a0`、`f1731fb` |
| `UI-17` | 图表与文案可读性 | 图表 tooltip 绑完整原标题（仅轴截断）；ID 旁显可读标题/空间并直达；「未归档根目录」→「未分类」；补齐中文审计/来源/资源/权威/看板标签；合并多角色去重排序 | `4aaf33f`、`6f18c6c`、`f30990d`、`4a26751`、`7f4af4e`、`5e2c90b`、`cc435da`、`3d74ed5`、`3115dc2` |
| `UI-18` | 视觉收敛与三态完整性 | 沉淀公共 UI 原语、折叠低频导入表单、模型配置双栏宽表单、用户菜单无边框轻胶囊；`doc_count` 由后端聚合；快捷查找/管理页补齐 `loading/error/empty` 三态 | `54ab3f4`、`0727c4f`、`0200c1b`、`66d0b91`、`9297e45`、`e929d6e` |
| `UI-19` | 能力显隐、深链与无障碍 | OCR 隐藏不支持的「获取模型列表」；区分可见/可写空间；合并入口保留旧 URL 兼容；安全 Markdown 表格与内联引用、`⌘K`、阅读页搜索分页；抽屉补 ARIA；越界预设题标「拒答示例」；统计口径加说明；截图脱敏并核对分辨率 | `4c7a0a6`、`b5cfec4`、`8d731be`、`a9ab881`、`986f099`、`f51014d`、`4efee5e`、`00126a0`、`a02647f`、`9988ae4`、`eeefe21`、`fc83789`、`92c0dca` |

---

## 2. 登录、登录失效、OIDC、Keycloak 与权限边界（`AUTH-*`）

| ID | 阶段 / 症状 | 根因 | 必做解法 | 证据 |
| :--- | :--- | :--- | :--- | :--- |
| `AUTH-01` | 登录失效快、并发 401、上传/反馈/导出未续期、回调反复解绑 | 缺静默续期与单飞合并；散落原生 `fetch()`；回调引用抖动 | Keycloak 调会话续航 + RT 轮换 + 禁用即踢会话；前端统一 `fetchWithAuth`（兼容 `FormData`、401 单飞续期重试、终态派发 `ai-kb:unauthorized`）；用 `authRef` 稳定 `tokenRefresher`；监听过期/续期失败事件提前弹窗 | `958bafc`、`9f37040`、`ab29ce2`、`aac6b38`、`2e64e80` |
| `AUTH-02` | 登录页 CSS 不生效、边框不齐、双箭头、冗余语言下拉 | Keycloak 26 静态样式 30 天强缓存；默认语言切换器异常 | 样式文件带版本号（`ai-kb-v2.css` → `v3.css`）；对齐输入框等高边框；单语站直接隐藏语言下拉 | `080ad38`、`cced8c7`、`8cf33a1`、`907a60e`、`ec8f062` |
| `AUTH-03` | 已禁用成员持旧 JWT 仍可调用；成员变更跨系统不一致 | 仅登录态拦截；先写本地库再调外部身份服务 | 运行时返回 **`403`** 拦截已禁用成员；更新顺序严格为 **先校 Keycloak → 再改 OpenFGA → 最后写 PG**；移出空间级联撤销项目权限 | `e02c61b`、`91385b6`、`e3825c2`、`0574ed4`、`c83736c` |
| `AUTH-04` | 未登录死循环 / 幽灵回跳 | 守卫未区分续期中、失败与回调页 | 加防死循环与防幽灵回跳守卫；问答台未登录提前拦截提示 | `7cea8dd`、`579740f` |
| `AUTH-05` | `OIDC_ISSUER` 双协议头 / 普通用户看到 `Tenant ID` | `PUBLIC_DOMAIN` 口径混用；User Profile 未收权 | `PUBLIC_DOMAIN` 全仓统一完整 Origin；`tenant_id` 仅限管理员可见/可改并幂等更新；默认租户定为 `default`（支持 `DEFAULT_TENANT_ID`） | `67106e2`、`4660d8e`、`b65fb3c` |

---

## 3. 前端工程化、跨平台与测试（`FE-*`）

| ID | 陷阱 / 症状 | 必做解法 | 证据 |
| :--- | :--- | :--- | :--- |
| `FE-01` | macOS `TS1261` + Vite 404 白屏 | 禁同目录仅靠大小写区分文件名（如 `TablePagination.tsx` vs `tablePagination.ts`）；改名后重启 Vite 清缓存 | 本会话实测 |
| `FE-02` | Bash 变量紧跟全角中文冒号报错 | `echo "编辑 $OUT_FILE：..."` 必须写 `${OUT_FILE}：` | `ead245e` |
| `FE-03` | `node --test` 不编译 `.tsx` | 纯函数/请求封装拆至 `.ts` 并接入 CI、Release 与 `verify-all` | `1d7e836`、`e27a401` |
| `FE-04` | 异步切换竞态、搜索抖动、改名创建重复提交 | 统一 `AbortController`；重命名失败保编辑态；审计搜索防抖/懒加载/筛选重置页码；按原始登记校验改名后的创建重试 | `f0e1b2a`、`32e6c04`、`a5f31be`、`824cb3b`、`2c16618`、`e06234a`、`7e9c629` |
| `FE-05` | CI `pnpm` / DevContainer 失配 | 前端 CI 对齐 `pnpm` 11 兼容 `allowBuilds`；DevContainer 按环境调整 `corepack prepare pnpm@latest` | `5c8c0b5`、`b172159` |

---

## 4. SSE 流式问答、RAG、模型与评测（`RAG-*`）

- `RAG-01` **截断不入库**：`max_tokens` 截断须透传标识，禁作为完整结论写入历史；按需升至 `2048` 并渲染引用 Markdown（`3390dec`、`426ee54`、`37e2dc1`）。
- `RAG-02` **流终态、阶段反馈与异常收口**：全协议流终态校验、SSE 检索阶段栏、证据芯片、耗时拆分、历史浮层与 `reasoning` 透传（`7d3deb2`、`cd3dd04`、`272c193`）；处理**流中断清理、重排空响应降级与会话隔离**（`6786892`）。
- `RAG-03` **撤权历史服务端重建**：读取历史时按 OpenFGA 复核权限与发布状态，由服务端重建脱敏历史（`863a77e`、`aef73e0`、`7dddfdb`、`3f0cfe7`）。
- `RAG-04` **检索管线与闭环**：向量版本隔离 + 两路 HNSW/词法 RRF + MMR 去重 + 可选 Rerank 降级（`fc872c1`、`1c1a23f`）；`RERANK_TOP_N=10` 配 A/B 脚本实测（`7317b67`、`0e43179`、`6c36c71`）；空召回改写与冲突自动入审作废飞轮（`cd6190a`）；管理员全空间反馈汇总与「需改进」筛选（`28c1d03`）。
- `RAG-05` **防间接注入**：FastMCP 参数钉死、CaMeL 防注入解析与入库脱敏提炼门禁（`a7d2ee4`、`a035ddf`）。
- `RAG-06` **国内模型源、超时与加密**：`hf-mirror` SSL EOF 切 ModelScope 与商用友好 ONNX；统一 `python:3.12-slim-bookworm`；本地 ONNX 评测单题超时放宽至 45s（`3c87a99`、`858832b`、`e59cbea`、`bd5a57f`）；区分 OpenAI Chat/Responses、支持 Anthropic/TEI、动态模型列表、API Key 加密落库并鉴权（`bc9969c`、`13ebc91`、`88b0926`、`c1156f2`）。
- `RAG-07` **评测口径**：区分 `Recall@K` 与 `Hit@K`（`bd15856`）；补 `reviewing` 未结案状态与英文线索词（`88c9687`）；严格校验引用编号（`42e5b83`）。

---

## 5. 文档解析、入库管道与 MCP（`ING-*`）

- `ING-01` **复用成熟解析库**：`markitdown` + `pdfplumber` + `markdownify` + 编码识别替代自研（`c356f0d`、`d97ebd7`）。
- `ING-02` **阻塞隔离与 OCR 加固**：文档解析进异步线程池；MinerU 外部 OCR 加固异常响应与超时校验（`9f1168e`、`89e0709`、`bf4d777`）。
- `ING-03` **租户隔离与异步失败账本**：`storage_uri` 统一 `s3://documents/<tenant_id>/`（`fd4f947`、`12c1a20`）；M2M → Taskiq + Valkey → PG17 状态 + 失败账本 + 派发失败回写 + `authz_outbox` 幂等排空（`233b0fc`、`72fa9b9`、`8079fa9`、`42e5b83`）；选填标题自动提炼 + 默认模式 `auto`（`463a298`、`e942758`）。
- `ING-04` **MCP 端点**：标准 Streamable HTTP `/mcp`、4 个受控只读工具 + `ping` 心跳 + 接入面板，校验错误正确序列化并返回 `folder_id`（`56678a8`、`fdfe89a`、`b85dc10`）。

---

## 6. 后端、数据库与一致性（`DB-*`）

- `DB-01` **列名漂移**：排序误用 `chunk_index` 而真实列为 `ordinal` 导致导出 `HTTP 500`（`1788d38`）。
- `DB-02` **PgBouncer + `asyncpg`**：事务池必须开启 `pool_pre_ping`、`pool_recycle` 并**关闭语句缓存**（`0a84992`）；`jsonb` 参数显式 cast/序列化（`ebd06cb`）。
- `DB-03` **FORCE RLS 与最小权限**：拆分应用/迁移角色、迁移直连，16+ 表开启 `FORCE RLS`（`70ca181`、`2354e86`、`9d3824b`、`949d60f`）。
- `DB-04` **切片与目录外键**：`ordinal` 保序迁移、跨库移动同步切片冗余字段、删空目录前解绑已逻辑删除文档防复合外键报错（`a5e926c`、`fe3688c`、`7e3300e`、`8194a81`）。
- `DB-05` **OpenFGA 一致性**：对齐 `admin`/`update_acl`、批量鉴权分片、写入幂等、清理迁移残留旧元组、禁过期迁移迟到补偿写回（`df64298`、`050c163`、`2f1e448`、`8e91bef`、`3390dec`、`7d3deb2`、`ab3aa65`、`b172159`）。
- `DB-06` **墓碑并发与时钟分离**：首次删除墓碑表 + PG 顾问锁 + 同时间戳删除优先 + 统一有效目录归属（`383ebe0`、`9e13df8`、`de981f5`）。
- `DB-07` **审核流竞态与全入口门禁**：行锁锁定被审文档、**锁外鉴权**；列表前置过滤、拦截已删除候选、仅目录权限不 500、终态锁定、禁越权升格；Web 详情与 MCP 同步校验（`1edaf05`、`aef73e0`、`ead245e`、`52c2999`、`2d4b293`、`3f0cfe7`）。
- `DB-08` **引用归属、导出重名与探针**：旧引用按 `chunk_id` 回溯同步校 `document_id`（`870713d`）；防压缩包重名覆盖（`b172159`）；`/ready` 实查 DB 迁移与 OpenFGA（`ab3aa65`、`b7cb738`）；灾备演练独立库名隔离 + 三库与 RustFS 对账（`050c163`、`383ebe0`、`7dddfdb`、`3f0cfe7`、`b7cb738`）。

---

## 7. Docker 容器、编排与基础设施（`OPS-*`）

- `OPS-01` **非 root 镜像分级（禁一刀切）**：
  - API 镜像（非特权端口）→ 切 `appuser`（`uid/gid=10001`）并实测 `build` + `id` + `/health`（`8a9ffcc`）；
  - 官方 `postgres`/`pgvector` → **严禁盲加 `USER postgres`**（破坏冷启动 `gosu` 降权，`ea83468`）；
  - Caddy 绑定 `80` 端口 → 须联动改代理再切非 root；首期拓扑 MCP 发现端点直连后端防 `502`（`20bf8de`）；生产挂载 `agentgateway`（`4efee5e`、`1ee9d75`）；
  - 挂载命名卷服务 → 核查既有卷 `root` 属主；纯 Worker → 不强套 Web `HEALTHCHECK`。
- `OPS-02` **依赖与生产编排**：`pg_bigm` 标签/路径与 `USE_PGXS=1`（`fd777c3`、`08db9f2`、`ae88b28`）；PG/Centrifugo/OpenFGA/ClickHouse/Cube 早期缺陷（`f0b0447`）；Cube v1.8.35 移除废弃 `dbType` 配 `memory` 缓存（`1b4f0d8`）；RustFS 建桶与 Langfuse v4 必填项（`70ca181`）；强固定 `APP_VERSION` 禁 `:latest`（`47a797d`）；禁打印明文密码（`79c5958`）；M2M 凭据与重排参数边界（`1b90ee7`）；生产密钥生成与镜像健康检查（`83f4c9d`）；单独备份 `MODEL_CONFIG_ENCRYPTION_KEY` 与同步 `KEYCLOAK_ADMIN`（`ead245e`、`605b475`、`bff3948`）；零硬编码幂等引导 `bootstrap-prod-admin.py`（`8a9353f`）；暂不部署重型服务决策留档（`2800114`、`65bed18`）。

---

## 8. CI/CD、发版、锁文件、协议与 AI 原生（`CI-*`）

- `CI-01` **`uv.lock` 防撞号**：按本地包 `name = "..."` 精准替换版本号，禁全局替换 `version = "..."`（`0f6788c`、`ab718ea`）。
- `CI-02` **Immutable Releases 与跨工作流**：`Draft → 上传资产 → Publish`；`GITHUB_TOKEN` 创建 Release 不触发 `on: release`，下游改用 `workflow_call`（`bff3948`、`08a80d2`）。
- `CI-03` **单一事实源与门禁**：版本校验收口 13→15→16→17 处（`a3ea42f`、`906c645`、`2985880`、`d48c8d6`）；前端单测、`gen-prod-env`、生产 Compose 渲染接入 CI（`1d7e836`、`c5e8e14`）；发版核查 repo/live/pages 三端 OpenAPI 哈希一致（`0f6788c`、`ab718ea`）。
- `CI-04` **外部 Registry 与 Actions 安全**：MCP `server.json` `description <= 100` 字符（`515e39f`），推荐 OIDC 无密钥发布（`3be835a`）；Actions 配最小 `permissions`、`concurrency`、`timeout-minutes`、`persist-credentials: false`、不可信上下文经 `env:` 中转（`0f21d83`、`fca8492`、`6156ee8`）。
- `CI-05` **协议、供应链与 AI 原生入口**：MIT 切 Apache-2.0 须补 `NOTICE` 并修正 README 历史版本说明（`017aaad`、`a23bd4d`）；补齐 `.gitattributes`、`CODEOWNERS`、`release.yml`、YAML Issue Forms、`CODE_OF_CONDUCT.md`、`SUPPORT.md`、SBOM/SLSA v1（`d48c8d6`、`fca8492`）；`AGENTS.md` SSOT + 薄壳 `CLAUDE.md`/Copilot + `site/llms.txt` + A2A Agent Card + `SKILL.md`（禁宽泛 `allowed-tools`）+ 固定 digest `devcontainer.json` + GitHub Pages OpenAPI 门户（`71fc264`、`6ae827d`、`2985880`、`d872b66`、`e14465f`）。

---

## 9. 防幻觉元经验（`META-*`）

- `META-01` **「看起来对」≠「真实可用」**：关键缺陷（导出 `500`、表格闪烁、`1280px` 换行、`<select>` 双箭头/贴顶、侧栏跳动、`TS1261` 白屏、Blob 过早 revoke、Bash 全角冒号、DB 镜像盲加 `USER`）均由真实端到端操作/实机构建暴露。
- `META-02` **改动后立刻跑全量门禁**：避免停在局部单测漏掉路由、锁文件、出生证明或集成回归。
- `META-03` **体检/评分脚本必配反例测试**：验证空目录、边界场景与豁免分类（如 `INFO` 不计分母、`WARN` 计 `0`）。
- `META-04` **敏感数据零入仓**：真实业务数据、截图、凭据第一时间加 `.gitignore` 并清理历史引用（`fc83789`）。
