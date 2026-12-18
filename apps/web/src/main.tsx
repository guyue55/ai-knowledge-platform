import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { AuthProvider, useAuth } from 'react-oidc-context';
import { oidcConfig } from './auth/oidcConfig';
import './index.css';

type TabKey = 'chat' | 'ingest' | 'review' | 'analytics';

interface Citation {
  document_id: string;
  chunk_id: string;
  authority_tier: string;
  source_url: string;
  snippet: string;
}

interface QAResponse {
  trace_id: string;
  refused: boolean;
  answer: string;
  citations: Citation[];
  top_score: number;
}

interface ReviewItem {
  id: string;
  document_id: string;
  candidate_generation: number;
  reason: string;
  status: string;
  reviewer_id: string | null;
}

interface AnalyticsResponse {
  metric: string;
  total_records: number;
  sql_validated: boolean;
  series: { label: string; count: number }[];
}

interface ProjectItem {
  id: string;
  name: string;
  is_public: boolean;
}

const NAV_ITEMS: { key: TabKey; label: string; desc: string }[] = [
  { key: 'chat', label: 'AI 问答台', desc: 'pgvector HNSW + pg_bigm 混合检索 + OpenFGA 两段式过滤 + 引用溯源' },
  { key: 'ingest', label: '通用知识入库', desc: '源无关 /api/v1/ingest（raw/distill/auto + Presidio 脱敏 + discard 门禁）' },
  { key: 'review', label: '知识审核台', desc: '高影响或与 official 条目冲突的候选卡片 HITL 裁决队列' },
  { key: 'analytics', label: '确定性统计看板', desc: 'PG17 RLS + DuckDB 2.0 + SQLGlot 只读 AST 校验确定性聚合' },
];

function WorkspaceShell() {
  const auth = useAuth();
  const [activeTab, setActiveTab] = useState<TabKey>('chat');
  const [question, setQuestion] = useState('GKE 集群');
  const [loading, setLoading] = useState(false);
  const [qaResult, setQaResult] = useState<QAResponse | null>(null);
  const [qaError, setQaError] = useState<string | null>(null);
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null);

  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [reviewMsg, setReviewMsg] = useState<string | null>(null);

  const [metric, setMetric] = useState<'by_product' | 'by_status' | 'by_authority'>('by_product');
  const [analytics, setAnalytics] = useState<AnalyticsResponse | null>(null);
  const [analyticsErr, setAnalyticsErr] = useState<string | null>(null);

  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [ingestProj, setIngestProj] = useState('');
  const [ingestTitle, setIngestTitle] = useState('浏览器实测工单：Redis 连接数超限');
  const [ingestContent, setIngestContent] = useState(
    '联系手机 13900001111。\n根因：Valkey 连接未复用。\n解决方案：启用连接池并限制单节点最大并发。'
  );
  const [ingestMode, setIngestMode] = useState<'raw' | 'distill' | 'auto'>('distill');
  const [ingestResult, setIngestResult] = useState<string | null>(null);

  const current = NAV_ITEMS.find((i) => i.key === activeTab) ?? NAV_ITEMS[0];

  const authHeaders = (): Record<string, string> => {
    const h: Record<string, string> = { 'Content-Type': 'application/json' };
    if (auth.user?.access_token) h.Authorization = `Bearer ${auth.user.access_token}`;
    return h;
  };

  const handleAsk = async () => {
    setLoading(true);
    setQaError(null);
    setFeedbackMsg(null);
    try {
      const res = await fetch('/api/v1/qa/query', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ question, top_k: 5, confidence_threshold: 0.15 }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
      setQaResult((await res.json()) as QAResponse);
    } catch (err) {
      setQaError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleFeedback = async (vote: 'up' | 'down') => {
    if (!qaResult || !auth.user?.access_token) return;
    const res = await fetch('/api/v1/feedback', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ trace_id: qaResult.trace_id, vote }),
    });
    if (res.ok) setFeedbackMsg(vote === 'up' ? '已记录点赞反馈' : '已记录点踩反馈');
    else if (res.status === 409) setFeedbackMsg('该回答已提交过反馈，禁止重复刷分');
    else setFeedbackMsg(`反馈提交失败：HTTP ${res.status}`);
  };

  const loadReviews = async () => {
    if (!auth.user?.access_token) return;
    const res = await fetch('/api/v1/reviews', { headers: authHeaders() });
    if (res.ok) setReviews(((await res.json()) as { items: ReviewItem[] }).items);
  };

  const actReview = async (id: string, action: 'approve' | 'reject') => {
    const res = await fetch(`/api/v1/reviews/${id}/${action}`, { method: 'POST', headers: authHeaders() });
    if (res.ok) {
      setReviewMsg(action === 'approve' ? `已批准 ${id} 并升格为 curated` : `已驳回 ${id}`);
      await loadReviews();
    }
  };

  const loadAnalytics = async (selected: 'by_product' | 'by_status' | 'by_authority') => {
    if (!auth.user?.access_token) return;
    setAnalyticsErr(null);
    try {
      const res = await fetch('/api/v1/analytics/query', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ metric: selected }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
      setAnalytics((await res.json()) as AnalyticsResponse);
    } catch (err) {
      setAnalyticsErr(err instanceof Error ? err.message : String(err));
    }
  };

  const loadProjects = async () => {
    if (!auth.user?.access_token) return;
    const res = await fetch('/api/v1/workspace/projects', { headers: authHeaders() });
    if (res.ok) {
      const list = ((await res.json()) as { projects: ProjectItem[] }).projects;
      setProjects(list);
      if (list.length > 0 && !ingestProj) setIngestProj(list[0].id);
    }
  };

  const handleIngest = async () => {
    if (!ingestProj) return;
    setIngestResult(null);
    const res = await fetch('/api/v1/workspace/ingest', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({
        project_id: ingestProj,
        title: ingestTitle,
        content: ingestContent,
        ingest_mode: ingestMode,
        ticket_status: 'done',
      }),
    });
    const text = await res.text();
    setIngestResult(res.ok ? `入库完成：${text}` : `入库失败 (HTTP ${res.status})：${text}`);
  };

  useEffect(() => {
    if (activeTab === 'ingest') void loadProjects();
    if (activeTab === 'review') void loadReviews();
    if (activeTab === 'analytics') void loadAnalytics(metric);
  }, [activeTab, metric, auth.isAuthenticated]);

  const maxCount = Math.max(1, ...(analytics?.series.map((s) => s.count) ?? [1]));

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      <header className="h-14 border-b border-slate-200 bg-white px-6 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-xs font-bold text-white">
            KB
          </span>
          <span className="font-semibold tracking-tight">AI知识库</span>
          <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
            多租户私密隔离
          </span>
        </div>

        <div className="flex items-center gap-3 text-sm">
          {auth.isLoading ? (
            <span className="text-slate-500">正在检查登录态…</span>
          ) : auth.isAuthenticated ? (
            <>
              <span className="text-slate-600">{auth.user?.profile?.preferred_username || '已登录用户'}</span>
              <button
                type="button"
                onClick={() => void auth.signoutRedirect()}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100"
              >
                退出登录
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => void auth.signinRedirect()}
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              OIDC 登录
            </button>
          )}
        </div>
      </header>

      <div className="flex flex-1">
        <aside className="w-56 border-r border-slate-200 bg-white p-3 space-y-1">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => setActiveTab(item.key)}
              className={`w-full rounded-lg px-3 py-2 text-left text-sm transition ${
                activeTab === item.key
                  ? 'bg-slate-900 text-white font-medium'
                  : 'text-slate-700 hover:bg-slate-100'
              }`}
            >
              {item.label}
            </button>
          ))}
        </aside>

        <main className="flex-1 p-6">
          <div className="mx-auto max-w-4xl rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h1 className="text-lg font-semibold">{current.label}</h1>
            <p className="mt-1.5 text-sm text-slate-600">{current.desc}</p>

            {auth.error && (
              <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                OIDC 状态提示：{auth.error.message}
              </div>
            )}

            {activeTab === 'chat' && (
              <div className="mt-5 space-y-4">
                <div className="flex gap-2">
                  <input
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    placeholder="输入问题，例如：GKE 集群 / Cloud SQL / Compute Engine"
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={loading || !question.trim()}
                    onClick={() => void handleAsk()}
                    className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    {loading ? '检索中…' : '提问'}
                  </button>
                </div>

                {qaError && (
                  <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                    {qaError}
                  </div>
                )}

                {qaResult && (
                  <div
                    className={`rounded-lg border p-4 text-sm ${
                      qaResult.refused
                        ? 'border-amber-200 bg-amber-50 text-amber-900'
                        : 'border-slate-200 bg-slate-50 text-slate-800'
                    }`}
                  >
                    <div className="whitespace-pre-wrap">{qaResult.answer}</div>
                    {qaResult.citations.length > 0 && (
                      <div className="mt-3 border-t border-slate-200 pt-3 space-y-2">
                        <div className="text-xs font-medium text-slate-500">
                          原文引用溯源（共 {qaResult.citations.length} 条，最高相关度 {qaResult.top_score.toFixed(2)}）
                        </div>
                        {qaResult.citations.map((c) => (
                          <div key={c.chunk_id} className="rounded border border-slate-200 bg-white p-2 text-xs">
                            <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px]">
                              {c.authority_tier}
                            </span>
                            {c.source_url ? (
                              <a href={c.source_url} target="_blank" rel="noreferrer" className="text-blue-600 underline">
                                {c.source_url}
                              </a>
                            ) : (
                              <span className="text-slate-500">{c.document_id}</span>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                    {!qaResult.refused && (
                      <div className="mt-3 flex items-center gap-2 text-xs">
                        <button
                          type="button"
                          onClick={() => void handleFeedback('up')}
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 hover:bg-slate-100"
                        >
                          有帮助
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleFeedback('down')}
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 hover:bg-slate-100"
                        >
                          不准确
                        </button>
                        {feedbackMsg && <span className="text-slate-600">{feedbackMsg}</span>}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {activeTab === 'ingest' && (
              <div className="mt-5 space-y-3 text-sm">
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">目标项目（OpenFGA 已授权）</label>
                  <select
                    value={ingestProj}
                    onChange={(e) => setIngestProj(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.id})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex gap-2">
                  <input
                    value={ingestTitle}
                    onChange={(e) => setIngestTitle(e.target.value)}
                    placeholder="标题"
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                  <select
                    value={ingestMode}
                    onChange={(e) => setIngestMode(e.target.value as 'raw' | 'distill' | 'auto')}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="distill">distill（工单/对话脱敏提炼）</option>
                    <option value="raw">raw（正式文档保真）</option>
                    <option value="auto">auto（自动路由）</option>
                  </select>
                </div>
                <textarea
                  rows={4}
                  value={ingestContent}
                  onChange={(e) => setIngestContent(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  disabled={!ingestProj || !ingestTitle.trim()}
                  onClick={() => void handleIngest()}
                  className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  提交沉淀入库
                </button>
                {ingestResult && (
                  <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900 break-all">
                    {ingestResult}
                  </div>
                )}
              </div>
            )}

            {activeTab === 'review' && (
              <div className="mt-5 space-y-3">
                {reviewMsg && <div className="text-xs text-emerald-700">{reviewMsg}</div>}
                {reviews.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
                    当前租户暂无待审核冲突条目
                  </div>
                ) : (
                  reviews.map((r) => (
                    <div key={r.id} className="flex items-center justify-between rounded-lg border border-slate-200 p-3 text-sm">
                      <div>
                        <div className="font-medium">{r.document_id} · {r.reason}</div>
                        <div className="text-xs text-slate-500">状态：{r.status} · 代次 v{r.candidate_generation}</div>
                      </div>
                      {r.status === 'pending' && (
                        <div className="flex gap-2">
                          <button
                            type="button"
                            onClick={() => void actReview(r.id, 'approve')}
                            className="rounded bg-emerald-600 px-3 py-1 text-xs text-white hover:bg-emerald-700"
                          >
                            批准升格
                          </button>
                          <button
                            type="button"
                            onClick={() => void actReview(r.id, 'reject')}
                            className="rounded border border-slate-300 px-3 py-1 text-xs hover:bg-slate-100"
                          >
                            驳回
                          </button>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {activeTab === 'analytics' && (
              <div className="mt-5 space-y-4">
                <div className="flex gap-2">
                  {(
                    [
                      ['by_product', '按产品模块分布'],
                      ['by_status', '按入库状态分布'],
                      ['by_authority', '按权威层级分布'],
                    ] as const
                  ).map(([k, label]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setMetric(k)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                        metric === k ? 'bg-slate-900 text-white' : 'border border-slate-300 bg-white text-slate-700'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                {analyticsErr && <div className="text-xs text-rose-600">{analyticsErr}</div>}
                {analytics && (
                  <div className="space-y-2 rounded-lg border border-slate-200 p-4">
                    <div className="text-xs text-slate-500">
                      总计 {analytics.total_records} 条租户记录 · SQLGlot 只读 AST 校验：{analytics.sql_validated ? '通过' : '未通过'}
                    </div>
                    {analytics.series.map((item) => (
                      <div key={item.label} className="space-y-1">
                        <div className="flex justify-between text-xs">
                          <span className="truncate pr-4 text-slate-700">{item.label}</span>
                          <span className="font-mono font-medium">{item.count}</span>
                        </div>
                        <div className="h-2 w-full rounded bg-slate-100">
                          <div
                            className="h-2 rounded bg-slate-900"
                            style={{ width: `${Math.max(4, (item.count / maxCount) * 100)}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthProvider {...oidcConfig}>
      <WorkspaceShell />
    </AuthProvider>
  </StrictMode>
);
