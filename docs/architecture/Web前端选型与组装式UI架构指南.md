# Web 前端选型与组装式 UI 架构指南

> **调研基准时间**：2026 年 12 月
> **核心问题**：企业级 AI-Native Web 项目的界面层，是拿开源成品二开、自己从零手写，还是用成熟积木拼装？

---

## 一、 结论先行：不要拿“聊天成品”二开，也不要“从零手写组件”

业界 2026 年最稳妥、研发人效最高的方案是：**自研极薄的业务导航壳 + 成熟开源 UI 积木拼装（Composable UI Stack）**。

- **为什么不建议用 `Open WebUI` / `LobeChat` / `LibreChat` 二开做主系统？**
  1. **架构强耦合**：这类产品内部的用户表、MongoDB/PG 结构、会话状态全围绕“通用 ChatGPT 平替”设计；硬塞进 `OpenFGA` 细粒度权限、知识审核台、在线协同 Wiki、多年趋势分析看板与业务审批流，**改造成本远高于自搭薄壳**，且后续无法跟随上游升级。
  2. **协议限制（关键避坑）**：
     - **`Open WebUI`（`v0.14.0`）**：采用自定义 **Open WebUI License**，超过 **50 用户**或去除品牌标识商用均需商业授权；
     - **`LobeChat`（`v1.x`）**：采用 **LobeHub Community License**，禁止直接基于源码构建商业衍生/托管产品；
     - **`LibreChat`（`v0.7.x+`）**：采用 **MIT** 协议，无上述商业限制，但仍只适合作为“纯对话入口”。
- **什么时候才直接用成品？**
  - 如果你**只需要一个独立的“员工通用 AI 对话入口”**（不涉及复杂知识审核、协同文档与业务管理），直接部署 **`LibreChat`（MIT）** 对接 `Agentgateway`，零前端开发量；
  - 如果是 Python 算法团队做**内部原型/单功能演示工具**，可用 **`Chainlit`（`v2.x`, Apache-2.0）**。

---

## 二、 组装式前端积木清单（全部 MIT / Apache-2.0，零重复造轮子）

真正的 Web 界面研发，**90% 的复杂交互已被成熟开源组件包圆**，团队只需做路由布局与业务字段绑定：

| Web 界面模块 | 推荐成熟开源组件 | 2026 版本与协议 | 帮我们省掉什么“造轮子”工作 |
| :--- | :--- | :--- | :--- |
| **基础组件与设计系统** | **[shadcn/ui](https://github.com/shadcn-ui/ui)** + Tailwind CSS v4 (`@tailwindcss/vite`) | `v4.3.x`, **MIT** | CSS-first 无配置文件；直接拥有弹窗、抽屉、表单、Command K 全局搜索等企业级组件源码 |
| **前端 OIDC 认证客户端** | **`oidc-client-ts`** + **`react-oidc-context`** | `v3.x`, **Apache-2.0 / MIT** | 原生对接 Keycloak 26 Standard Flow + PKCE，零手写登录重定向与 Token 续期逻辑 |
| **管理后台 / 知识审核台 / 权限配置** | **[Refine](https://github.com/refinedev/refine)** + **[TanStack Table](https://github.com/TanStack/table)** | `v9.x` (Table), **MIT** | 无头 CRUD 状态管理、分页筛选、批量审核动作，砍掉 70% 后台界面开发 |
| **AI 对话工作台与流式交互** | **[Assistant-UI](https://github.com/assistant-ui/assistant-ui)** + **AG-UI 1.0** | `v0.15.40`, **MIT** | 开箱即用流式打字、停止/重生成、分支对话、引用溯源、工具卡片、`interrupt()` 审批弹窗 |
| **协同知识库 / 文档编辑器** | **[Tiptap](https://github.com/ueberdosis/tiptap)** | `v3.35.x`, **MIT**（核心） | Slash 命令、Markdown 双向同步、表格、代码高亮与 Yjs 多人协同 |
| **统计总结与多年趋势看板** | **[Apache ECharts](https://github.com/apache/echarts)**<br>*可选嵌入式 BI*：**Apache Superset** / **[Evidence](https://github.com/evidence-dev/evidence)** | `v6.1.0+`, **Apache-2.0**<br>Evidence (**MIT**) | 对话内动态图表渲染直接用 ECharts；独立管理驾驶舱可按需嵌入 Superset 或 Evidence（SQL+MD 报表） |
| **前后端 API 契约与请求层** | **[Hey API (`@hey-api/openapi-ts`)](https://github.com/hey-api/hey-api)** | `v0.99.x`, **MIT** | 自动读取 FastAPI OpenAPI 生成 TS 类型与 TanStack Query Hooks，零手写请求胶水代码 |

---

## 三、 最终前端工程架构图

```text
┌───────────────────────────────────────────────────────────────────────────────────┐
│  薄业务外壳：React (Vite) + Tailwind + shadcn/ui + OpenID/Keycloak(或Better Auth) │
├────────────────────┬────────────────────┬────────────────────┬────────────────────┤
│   AI 对话与分析台   │   知识审核与权限台  │    在线知识 Wiki    │    数据趋势看板     │
│ Assistant-UI       │ Refine             │ Tiptap v3          │ Apache ECharts v6  │
│ + AG-UI 1.0        │ + TanStack Table   │ (Markdown/协同)    │ (+ 按需 Superset)   │
│ (含引用/审批弹窗)   │ + @hey-api 自动SDK  │                    │                    │
└─────────┬──────────┴─────────┬──────────┴─────────┬──────────┴─────────┬──────────┘
          └────────────────────┴────────────────────┴────────────────────┘
                                         │
                        [ Caddy/Traefik → Agentgateway / FastAPI ]
```

> **研发工作量实估**：采用该组装式方案后，前端团队**无需自研聊天引擎、流式协议、富文本内核、图表引擎、表格分页或 API 类型层**，全部精力只需聚焦于 **信息架构布局、知识审核卡片交互、以及权限显隐逻辑**。
