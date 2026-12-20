import { useEffect, useRef, useState } from 'react';
import { formatAuthorityTier } from '../../api/documentLabels';
import {
  AlertTriangle,
  BookmarkPlus,
  BookOpen,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  Loader2,
  RefreshCw,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  X,
} from 'lucide-react';
import { WorkspaceDocumentLink } from '../../components/ui/WorkspaceDocumentLink';
import { apiJson, streamQA, type Citation, type ProjectItem, type QAResponse } from '../../api/client';
import { SimpleMarkdown } from '../../components/ui/SimpleMarkdown';

interface ChatStep {
  stage: string;
  label: string;
}

interface ChatTurn {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  qa?: QAResponse;
  feedback?: string;
  steps?: ChatStep[];
  elapsedMs?: number;
}

const STARTER_PROMPTS: { text: string; tag?: string }[] = [
  { text: 'GKE 集群创建节点池选不到次要 IP 范围怎么排查？' },
  { text: 'Compute Engine 两台 VM 无法登录的原因是什么？' },
  { text: 'Cloud SQL 如何导出所有 login 信息与权限？' },
  { text: '请预测明年 Q4 公司股价走势', tag: '拒答示例' },
];

const CHAT_STORAGE_KEY = 'ai_kb_chat_turns_v1';

export function ChatPage({
  token,
  userScope,
  onLogin,
  initialPrompt,
  onClearInitialPrompt,
  onSaveAsKnowledge,
  onOpenDocument,
}: {
  token: string | undefined;
  userScope?: string;
  onLogin?: () => void;
  initialPrompt?: string | null;
  onClearInitialPrompt?: () => void;
  onSaveAsKnowledge?: (title: string, content: string) => void;
  onOpenDocument: (id: string, chunkId?: string) => void;
}) {
  const storageKey = userScope ? `${CHAT_STORAGE_KEY}:${userScope}` : CHAT_STORAGE_KEY;
  const [turns, setTurns] = useState<ChatTurn[]>(() => {
    if (!userScope) return [];
    try {
      const saved = sessionStorage.getItem(storageKey);
      return saved ? (JSON.parse(saved) as ChatTurn[]) : [];
    } catch {
      return [];
    }
  });
  const [input, setInput] = useState('');
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [projectId, setProjectId] = useState('');
  const [sessions, setSessions] = useState<{ id: string; title: string }[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedSteps, setExpandedSteps] = useState<Record<string, boolean>>({});
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!userScope) {
      setTurns([]);
      setActiveSessionId('');
      setActiveCitation(null);
      return;
    }
    try {
      const saved = sessionStorage.getItem(storageKey);
      setTurns(saved ? (JSON.parse(saved) as ChatTurn[]) : []);
    } catch {
      setTurns([]);
    }
    setActiveCitation(null);
    setError(null);
  }, [storageKey, userScope]);

  useEffect(() => {
    if (!token) {
      setProjects([]);
      setProjectId('');
      setSessions([]);
      setActiveSessionId('');
      return;
    }
    const controller = new AbortController();
    void apiJson<{ sessions: { id: string; title: string }[] }>('/api/v1/qa/sessions?limit=20', token, {
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) setSessions(res.sessions);
      })
      .catch(() => { /* fallback to sessionStorage */ });
    return () => controller.abort();
  }, [token]);

  const selectSession = async (sid: string) => {
    setActiveSessionId(sid);
    setActiveCitation(null);
    setError(null);
    if (!sid || !token) {
      setTurns([]);
      return;
    }
    try {
      const res = await apiJson<{
        messages: { id: string; role: 'user' | 'assistant'; content: string; citations: Citation[]; trace_id: string | null }[];
      }>(`/api/v1/qa/sessions/${encodeURIComponent(sid)}/messages`, token);
      setTurns(
        res.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          qa: m.role === 'assistant' && m.trace_id
            ? { trace_id: m.trace_id, refused: false, model_used: 'history', answer: m.content, citations: m.citations, top_score: 0 }
            : undefined,
        }))
      );
    } catch {
      setError('加载历史会话失败。');
    }
  };

  useEffect(() => {
    if (!token) {
      setProjects([]);
      setProjectId('');
      return;
    }
    const controller = new AbortController();
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/projects', token, {
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) setProjects(res.projects);
      })
      .catch(() => {
        if (!controller.signal.aborted) setProjects([]);
      });
    return () => controller.abort();
  }, [token]);

  useEffect(() => {
    if (!userScope) return;
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(turns.slice(-20)));
    } catch {
      // ignore quota errors
    }
  }, [turns, storageKey, userScope]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [turns, loading]);

  useEffect(() => {
    if (initialPrompt && initialPrompt.trim()) {
      void sendQuestion(initialPrompt);
      onClearInitialPrompt?.();
    }
  }, [initialPrompt]);

  const sendQuestion = async (rawQuestion: string) => {
    const q = rawQuestion.trim();
    if (!q || loading) return;
    if (!token) {
      setError('当前未登录或登录态已过期，请先点击「登录」后再提问。');
      return;
    }
    setError(null);
    setInput('');

    const userTurn: ChatTurn = { id: `u_${Date.now()}`, role: 'user', content: q };
    const assistantId = `a_${Date.now()}`;
    const startedAt = Date.now();
    const history = turns.slice(-4).map((t) => ({ role: t.role, content: t.content }));
    setTurns((prev) => [
      ...prev,
      userTurn,
      {
        id: assistantId,
        role: 'assistant',
        content: '',
        steps: [{ stage: 'preparing', label: '正在准备检索授权知识库…' }],
      },
    ]);
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;

    // 异步持久化会话与消息到服务端 PG17（失败不阻断问答体验）
    let sidForSave = activeSessionId;
    let assistantContent = '';
    let latestMeta: { trace_id: string; citations: Citation[] } | null = null;
    if (!sidForSave) {
      try {
        const created = await apiJson<{ id: string; title: string }>('/api/v1/qa/sessions', token, {
          method: 'POST',
          body: JSON.stringify({ title: q.slice(0, 32) }),
        });
        sidForSave = created.id;
        setActiveSessionId(created.id);
        setSessions((prev) => [created, ...prev]);
      } catch {
        sidForSave = '';
      }
    }
    if (sidForSave) {
      void apiJson(`/api/v1/qa/sessions/${encodeURIComponent(sidForSave)}/messages`, token, {
        method: 'POST',
        body: JSON.stringify({ role: 'user', content: q }),
      }).catch(() => {});
    }

    try {
      await streamQA(
        { question: q, top_k: 5, ...(projectId ? { project_id: projectId } : {}), history },
        token,
        {
          onStatus: (status) => {
            setTurns((prev) =>
              prev.map((t) => {
                if (t.id !== assistantId) return t;
                const existing = (t.steps ?? []).filter((s) => s.stage !== 'preparing');
                if (existing.some((s) => s.stage === status.stage && s.label === status.label)) {
                  return t;
                }
                return { ...t, steps: [...existing, { stage: status.stage, label: status.label }] };
              }),
            );
          },
          onMeta: (meta) => {
            latestMeta = { trace_id: meta.trace_id, citations: meta.citations };
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId
                  ? {
                      ...t,
                      qa: {
                        trace_id: meta.trace_id,
                        refused: meta.refused,
                        model_used: meta.model_used || 'streaming...',
                        answer: '',
                        citations: meta.citations,
                        top_score: meta.top_score,
                      },
                    }
                  : t
              )
            );
            if (meta.citations.length > 0) setActiveCitation(meta.citations[0]);
          },
          onDelta: (delta) => {
            assistantContent += delta;
            setTurns((prev) =>
              prev.map((t) => (t.id === assistantId ? { ...t, content: t.content + delta } : t))
            );
          },
          onDone: (done) => {
            const elapsedMs = Date.now() - startedAt;
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId && t.qa
                  ? {
                      ...t,
                      elapsedMs,
                      qa: { ...t.qa, model_used: done.model_used, refused: done.refused },
                    }
                  : t
              )
            );
            if (sidForSave && assistantContent.trim()) {
              void apiJson(`/api/v1/qa/sessions/${encodeURIComponent(sidForSave)}/messages`, token, {
                method: 'POST',
                body: JSON.stringify({
                  role: 'assistant',
                  content: assistantContent,
                  citations: latestMeta?.citations ?? [],
                  trace_id: latestMeta?.trace_id ?? done.trace_id ?? null,
                }),
              }).catch(() => {});
            }
          },
        },
        controller.signal
      );
    } catch (err) {
      if (!(err instanceof DOMException && err.name === 'AbortError')) {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      abortRef.current = null;
      setLoading(false);
    }
  };

  const handleFeedback = async (turnId: string, traceId: string, vote: 'up' | 'down') => {
    if (!token) return;
    const res = await fetch('/api/v1/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({ trace_id: traceId, vote }),
    });
    const msg = res.ok
      ? vote === 'up'
        ? '已记录点赞反馈'
        : '已记录反馈，将用于优化后续回答质量'
      : res.status === 409
        ? '该回答已评价过，禁止重复刷分'
        : `提交失败 (HTTP ${res.status})`;
    setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, feedback: msg } : t)));
  };

  return (
    <div className="flex h-[calc(100vh-7.5rem)] gap-4">
      {/* 左侧主对话区 */}
      <div className="flex flex-1 flex-col rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
          <div className="min-w-0">
            <h1 className="text-base font-semibold text-slate-900">AI 知识问答台</h1>
            <p className="truncate text-xs text-slate-500">
              在您有权访问的知识中寻找依据，并提供引用。
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {token && sessions.length > 0 && (
              <div className="inline-flex items-center gap-1">
                <select
                  aria-label="切换历史会话"
                  value={activeSessionId}
                  onChange={(e) => void selectSession(e.target.value)}
                  className="h-8 w-[184px] truncate whitespace-nowrap rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
                >
                  <option value="">新对话</option>
                  {sessions.map((s) => (
                    <option key={s.id} value={s.id} title={s.title}>
                      {s.title.length > 14 ? `${s.title.slice(0, 14)}…` : s.title}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {token && projects.length > 0 && (
              <select
                aria-label="问答知识库范围"
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                className="h-8 w-[152px] truncate whitespace-nowrap rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
              >
                <option value="">全部可见知识库</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            )}
            {turns.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setTurns([]);
                  setActiveSessionId('');
                  setActiveCitation(null);
                  setError(null);
                  try {
                    sessionStorage.removeItem(storageKey);
                  } catch {
                    // ignore
                  }
                }}
                className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-600 hover:bg-slate-50"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                清空对话
              </button>
            )}
            {token && activeSessionId && (
              <button
                type="button"
                aria-label="删除当前会话"
                title="删除当前会话"
                disabled={loading}
                onClick={() => {
                  const targetId = activeSessionId;
                  if (!window.confirm('确认删除当前历史会话及其全部消息吗？')) return;
                  void apiJson(`/api/v1/qa/sessions/${encodeURIComponent(targetId)}`, token, {
                    method: 'DELETE',
                  }).then(() => {
                    setSessions((prev) => prev.filter((s) => s.id !== targetId));
                    setActiveSessionId('');
                    setTurns([]);
                    setActiveCitation(null);
                  }).catch(() => setError('删除会话失败。'));
                }}
                className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-400 transition-colors hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-40"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
        {!token && (
          <div className="mx-5 mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
            <span className="inline-flex items-center gap-1.5">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
              当前未登录或登录态已过期，发消息前请先完成身份认证。
            </span>
            {onLogin && (
              <button
                type="button"
                onClick={onLogin}
                className="rounded-lg bg-amber-600 px-3 py-1 font-medium text-white hover:bg-amber-700"
              >
                立即登录
              </button>
            )}
          </div>
        )}

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {turns.length === 0 && (
            <div className="mx-auto max-w-2xl py-8 text-center">
              <div className="mx-auto mb-3 inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
                <Sparkles className="h-5 w-5" />
              </div>
              <h2 className="text-base font-semibold text-slate-900">直接向企业知识库与历史排障工单提问</h2>
              <p className="mt-1 text-xs text-slate-500">
                仅检索您有权访问的项目与子目录；无依据时严格拒答，绝不编造。
              </p>
              <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-left">
                {STARTER_PROMPTS.map((p) => (
                  <button
                    key={p.text}
                    type="button"
                    onClick={() => void sendQuestion(p.text)}
                    title={p.tag ? '超出知识库范围，用于演示防幻觉安全拒答机制' : undefined}
                    className="flex items-start justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-left text-xs text-slate-700 hover:border-indigo-300 hover:bg-indigo-50/40 transition"
                  >
                    <span>{p.text}</span>
                    {p.tag && (
                      <span className="shrink-0 rounded-full bg-slate-200/80 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                        {p.tag}
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </div>
          )}

          {turns.map((t) =>
            t.role === 'user' ? (
              <div key={t.id} className="flex justify-end">
                <div className="max-w-[78%] rounded-2xl rounded-tr-sm bg-slate-900 px-4 py-2.5 text-sm text-white shadow-sm">
                  {t.content}
                </div>
              </div>
            ) : (
              <div key={t.id} className="flex justify-start">
                <div
                  className={`max-w-[88%] rounded-2xl rounded-tl-sm border p-4 text-sm shadow-sm ${
                    t.qa?.refused
                      ? 'border-amber-200 bg-amber-50/80 text-amber-950'
                      : 'border-slate-200 bg-slate-50/70 text-slate-800'
                  }`}
                >
                  {t.steps && t.steps.length > 0 && (() => {
                    const isStreamingTurn = loading && !t.elapsedMs && !t.qa?.model_used?.startsWith('policy') && t.id === turns[turns.length - 1]?.id;
                    const isOpen = expandedSteps[t.id] ?? isStreamingTurn;
                    const lastStep = t.steps[t.steps.length - 1];
                    const summaryText = isStreamingTurn
                      ? lastStep.label
                      : `${t.qa?.refused ? '已完成检索 · 安全拒答' : `已完成检索 · 命中 ${t.qa?.citations.length ?? 0} 条依据`}${
                          typeof t.elapsedMs === 'number' ? ` · ${(t.elapsedMs / 1000).toFixed(1)}s` : ''
                        }`;
                    return (
                      <div className="mb-2.5 rounded-lg border border-slate-200/70 bg-white/70 px-2.5 py-1.5 text-[11px] text-slate-600">
                        <button
                          type="button"
                          onClick={() => setExpandedSteps((prev) => ({ ...prev, [t.id]: !isOpen }))}
                          className="flex w-full items-center justify-between gap-2 text-left"
                        >
                          <span className="inline-flex min-w-0 items-center gap-1.5">
                            {isStreamingTurn ? (
                              <Loader2 className="h-3 w-3 shrink-0 animate-spin text-indigo-500" />
                            ) : (
                              <Check className="h-3 w-3 shrink-0 text-emerald-600" />
                            )}
                            <span className="truncate font-medium">{summaryText}</span>
                          </span>
                          <ChevronDown className={`h-3 w-3 shrink-0 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                        </button>
                        {isOpen && (
                          <ol className="mt-1.5 space-y-1 border-t border-slate-100 pt-1.5 pl-4 list-decimal text-[11px] text-slate-500">
                            {t.steps.map((step, i) => (
                              <li key={`${step.stage}-${i}`}>{step.label}</li>
                            ))}
                          </ol>
                        )}
                      </div>
                    );
                  })()}

                  {t.qa?.refused && (
                    <div className="mb-2 inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-800">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      证据不足或无权限 · 已安全拒答
                    </div>
                  )}

                  <div className="leading-relaxed">
                    <SimpleMarkdown
                      content={t.content}
                      onCitationClick={(idx) => {
                        const target = t.qa?.citations[idx];
                        if (target) setActiveCitation(target);
                      }}
                    />
                  </div>

                  {t.qa && t.qa.citations.length > 0 && (
                    <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-200/80 pt-2.5">
                      <span className="text-[11px] font-medium text-slate-500">引用溯源：</span>
                      {t.qa.citations.map((c, idx) => (
                        <button
                          key={c.chunk_id}
                          type="button"
                          onClick={() => setActiveCitation(c)}
                          className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition ${
                            activeCitation?.chunk_id === c.chunk_id
                              ? 'border-indigo-500 bg-indigo-50 text-indigo-700 font-medium'
                              : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300'
                          }`}
                        >
                          <BookOpen className="h-3 w-3" />[{idx + 1}] {formatAuthorityTier(c.authority_tier)}
                        </button>
                      ))}
                    </div>
                  )}

                  {t.qa && (
                    <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span className="font-mono">
                        {t.qa.model_used === 'history'
                          ? '历史对话记录'
                          : `模型：${t.qa.model_used || 'local'} · 最高相关度 ${t.qa.top_score.toFixed(2)}`}
                      </span>
                      {!t.qa.refused && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              void navigator.clipboard?.writeText(t.content);
                              setCopiedId(t.id);
                              setTimeout(() => setCopiedId((prev) => (prev === t.id ? null : prev)), 1500);
                            }}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:bg-slate-100"
                          >
                            {copiedId === t.id ? (
                              <>
                                <Check className="h-3 w-3 text-emerald-600" /> 已复制
                              </>
                            ) : (
                              <>
                                <Copy className="h-3 w-3" /> 复制
                              </>
                            )}
                          </button>
                          <button
                            type="button"
                            disabled={loading}
                            onClick={() => {
                              const idx = turns.findIndex((x) => x.id === t.id);
                              const prevUser = idx > 0 ? turns[idx - 1] : null;
                              if (prevUser?.role === 'user') void sendQuestion(prevUser.content);
                            }}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:bg-slate-100 disabled:opacity-50"
                          >
                            <RefreshCw className="h-3 w-3" /> 重生成
                          </button>
                          {onSaveAsKnowledge && (
                            <button
                              type="button"
                              onClick={() => {
                                const idx = turns.findIndex((x) => x.id === t.id);
                                const prevUser = idx > 0 ? turns[idx - 1] : null;
                                onSaveAsKnowledge(prevUser?.content || 'AI 问答沉淀', t.content);
                              }}
                              className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50/70 px-2 py-0.5 text-indigo-700 hover:bg-indigo-100"
                            >
                              <BookmarkPlus className="h-3 w-3" /> 沉淀为知识
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleFeedback(t.id, t.qa!.trace_id, 'up')}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:bg-emerald-50 hover:text-emerald-700"
                          >
                            <ThumbsUp className="h-3 w-3" /> 有帮助
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleFeedback(t.id, t.qa!.trace_id, 'down')}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:bg-rose-50 hover:text-rose-700"
                          >
                            <ThumbsDown className="h-3 w-3" /> 不准确
                          </button>
                          {t.feedback && <span className="text-indigo-600 font-medium">{t.feedback}</span>}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            )
          )}

          {loading && (
            <div className="flex items-center gap-2 text-xs text-slate-500 px-2">
              <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-indigo-500" />
              正在检索授权知识并生成回答…
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
              请求失败：{error}
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void sendQuestion(input);
          }}
          className="border-t border-slate-100 bg-slate-50/50 p-3.5 flex gap-2"
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="输入问题，支持多轮追问（例如：GKE 集群节点池问题）…"
            className="flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
          />
          {loading ? (
            <button
              type="button"
              onClick={() => abortRef.current?.abort()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-rose-700"
            >
              <Square className="h-3.5 w-3.5" />
              停止
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
              提问
            </button>
          )}
        </form>
      </div>

      {/* 右侧原文溯源抽屉 */}
      {activeCitation && (
        <aside className="w-80 shrink-0 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm flex flex-col">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <BookOpen className="h-4 w-4 text-indigo-600" />
              原文溯源证据
            </div>
            <button
              type="button"
              onClick={() => setActiveCitation(null)}
              className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="mt-3 space-y-2.5 text-xs flex-1 overflow-y-auto">
            <div className="flex items-center gap-2">
              <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-mono font-medium text-indigo-700">
                {formatAuthorityTier(activeCitation.authority_tier)}
              </span>
              <span className="font-mono text-slate-400 truncate">{activeCitation.document_id}</span>
            </div>
            <WorkspaceDocumentLink documentId={activeCitation.document_id} chunkId={activeCitation.chunk_id} onOpen={onOpenDocument}
              className="block font-medium text-indigo-700 underline">
              查看知识库文档
            </WorkspaceDocumentLink>
            {activeCitation.source_url && (
              <a
                href={activeCitation.source_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-indigo-600 underline break-all"
              >
                <ExternalLink className="h-3 w-3 shrink-0" />
                {activeCitation.source_url}
              </a>
            )}
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 whitespace-pre-wrap leading-relaxed text-slate-700">
              {activeCitation.snippet}
            </div>
          </div>
        </aside>
      )}
    </div>
  );
}
