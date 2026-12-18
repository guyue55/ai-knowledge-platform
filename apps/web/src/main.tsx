import { StrictMode, useState } from 'react';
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

const NAV_ITEMS: { key: TabKey; label: string; desc: string }[] = [
  { key: 'chat', label: 'AI 问答台', desc: '两段式 OpenFGA 权限过滤 + 强制原文引用溯源 + 低置信度拒答' },
  { key: 'ingest', label: '通用知识入库', desc: '源无关 /api/v1/ingest（raw/distill/auto + Presidio 脱敏 + discard 门禁）' },
  { key: 'review', label: '知识审核台', desc: '高影响或与 official 条目冲突的候选卡片 HITL 裁决队列' },
  { key: 'analytics', label: '确定性统计看板', desc: 'Cube (analytics schema + RLS) 与 SQLGlot 校验只读分析' },
];

function WorkspaceShell() {
  const auth = useAuth();
  const [activeTab, setActiveTab] = useState<TabKey>('chat');
  const [question, setQuestion] = useState('PgBouncer 连接池耗尽');
  const [loading, setLoading] = useState(false);
  const [qaResult, setQaResult] = useState<QAResponse | null>(null);
  const [qaError, setQaError] = useState<string | null>(null);
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null);
  const current = NAV_ITEMS.find((i) => i.key === activeTab) ?? NAV_ITEMS[0];

  const handleAsk = async () => {
    setLoading(true);
    setQaError(null);
    setFeedbackMsg(null);
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (auth.user?.access_token) {
        headers.Authorization = `Bearer ${auth.user.access_token}`;
      }
      const res = await fetch('/api/v1/qa/query', {
        method: 'POST',
        headers,
        body: JSON.stringify({ question, top_k: 5 }),
      });
      if (!res.ok) {
        const text = await res.text();
        throw new Error(`HTTP ${res.status}: ${text}`);
      }
      setQaResult((await res.json()) as QAResponse);
    } catch (err) {
      setQaError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleFeedback = async (vote: 'up' | 'down') => {
    if (!qaResult || !auth.user?.access_token) return;
    setFeedbackMsg(null);
    const res = await fetch('/api/v1/feedback', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${auth.user.access_token}`,
      },
      body: JSON.stringify({ trace_id: qaResult.trace_id, vote }),
    });
    if (res.ok) {
      setFeedbackMsg(vote === 'up' ? '已记录点赞反馈' : '已记录点踩反馈（将进入降权/复核队列）');
    } else if (res.status === 409) {
      setFeedbackMsg('该回答已提交过反馈，禁止重复刷分');
    } else {
      setFeedbackMsg(`反馈提交失败：HTTP ${res.status}`);
    }
  };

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
                    placeholder="输入问题，例如：PgBouncer 连接池耗尽如何排查？"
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
                        <div className="text-xs font-medium text-slate-500">原文引用溯源</div>
                        {qaResult.citations.map((c) => (
                          <div key={c.chunk_id} className="rounded border border-slate-200 bg-white p-2 text-xs">
                            <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px]">
                              {c.authority_tier}
                            </span>
                            {c.source_url ? (
                              <a
                                href={c.source_url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-blue-600 underline"
                              >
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
