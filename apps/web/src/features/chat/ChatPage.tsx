import { useEffect, useRef, useState } from 'react';
import { formatAuthorityTier } from '../../api/documentLabels';
import {
  AlertTriangle,
  BookmarkPlus,
  BookOpen,
  Check,
  ChevronDown,
  Copy,
  Database,
  ExternalLink,
  Loader2,
  Plus,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
  X,
} from 'lucide-react';
import { WorkspaceDocumentLink } from '../../components/ui/WorkspaceDocumentLink';
import {
  apiJson,
  fetchWithAuth,
  streamQA,
  type AnswerMode,
  type AnswerSource,
  type Citation,
  type ProjectItem,
  type QAResponse,
  type SuggestedDoc,
} from '../../api/client';
import { SimpleMarkdown } from '../../components/ui/SimpleMarkdown';
import { SessionHistoryPopover, type ChatSessionItem } from './SessionHistoryPopover';

interface ChatStep {
  stage: string;
  label: string;
  duration_ms?: number;
  sources?: { document_id: string; authority_tier: string }[];
}

interface ChatTurn {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  qa?: QAResponse;
  feedback?: string;
  steps?: ChatStep[];
  reasoning?: string;
  retrievalMs?: number;
  elapsedMs?: number;
  redacted?: boolean;
  truncated?: boolean;
}

const STARTER_PROMPTS: { text: string; tag?: string }[] = [
  { text: 'GKE 集群创建节点池选不到次要 IP 范围怎么排查？' },
  { text: 'Compute Engine 两台 VM 无法登录的原因是什么？' },
  { text: 'Cloud SQL 如何导出所有 login 信息与权限？' },
  { text: '请预测明年 Q4 公司股价走势', tag: '拒答示例' },
];

const CHAT_STORAGE_KEY = 'ai_kb_chat_turns_v1';
const ANSWER_MODE_STORAGE_KEY = 'ai_kb_answer_mode_v1';

export function ChatPage({
  token,
  authLoading = false,
  userScope,
  onLogin,
  initialPrompt,
  onClearInitialPrompt,
  onSaveAsKnowledge,
  onOpenDocument,
}: {
  token: string | undefined;
  authLoading?: boolean;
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
  const [answerMode, setAnswerMode] = useState<AnswerMode>(() => {
    try {
      return localStorage.getItem(ANSWER_MODE_STORAGE_KEY) === 'hybrid' ? 'hybrid' : 'strict';
    } catch {
      return 'strict';
    }
  });
  const [sessions, setSessions] = useState<ChatSessionItem[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedSteps, setExpandedSteps] = useState<Record<string, boolean>>({});
  const abortRef = useRef<AbortController | null>(null);
  const sessionLoadRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [input]);

  const changeAnswerMode = (next: AnswerMode) => {
    setAnswerMode(next);
    try {
      localStorage.setItem(ANSWER_MODE_STORAGE_KEY, next);
    } catch {
      // ignore storage errors
    }
  };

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
    void apiJson<{ sessions: ChatSessionItem[] }>('/api/v1/qa/sessions?limit=30', token, {
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) setSessions(res.sessions);
      })
      .catch(() => { /* fallback to sessionStorage */ });
    return () => controller.abort();
  }, [token]);

  const selectSession = async (sid: string) => {
    sessionLoadRef.current?.abort();
    setActiveSessionId(sid);
    setActiveCitation(null);
    setError(null);
    if (!sid || !token) {
      setTurns([]);
      return;
    }
    const controller = new AbortController();
    sessionLoadRef.current = controller;
    try {
      const res = await apiJson<{
        messages: {
          id: string;
          role: 'user' | 'assistant';
          content: string;
          citations: Citation[];
          redacted?: boolean;
          trace_id: string | null;
          meta?: {
            refused?: boolean;
            answer_source?: AnswerSource;
            model_used?: string;
            top_score?: number;
            retrieval_ms?: number;
            elapsed_ms?: number;
            steps?: ChatTurn['steps'];
            reasoning?: string;
            suggested_docs?: SuggestedDoc[];
          };
        }[];
      }>(`/api/v1/qa/sessions/${encodeURIComponent(sid)}/messages`, token, {
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setTurns(
        res.messages.map((m) => {
          const isRedacted = Boolean(m.redacted);
          const meta = !isRedacted && m.meta ? m.meta : undefined;
          return {
            id: m.id,
            role: m.role,
            content: m.content,
            redacted: isRedacted,
            ...(meta?.steps && meta.steps.length > 0 ? { steps: meta.steps } : {}),
            ...(meta?.reasoning ? { reasoning: meta.reasoning } : {}),
            ...(typeof meta?.retrieval_ms === 'number' ? { retrievalMs: meta.retrieval_ms } : {}),
            ...(typeof meta?.elapsed_ms === 'number' ? { elapsedMs: meta.elapsed_ms } : {}),
            qa: m.role === 'assistant' && m.trace_id
              ? {
                  trace_id: m.trace_id,
                  refused: Boolean(meta?.refused),
                  answer_source: meta?.answer_source,
                  model_used: meta?.model_used || 'history',
                  answer: m.content,
                  citations: m.citations,
                  suggested_docs: meta?.suggested_docs ?? [],
                  top_score: typeof meta?.top_score === 'number' ? meta.top_score : 0,
                }
              : undefined,
          };
        })
      );
    } catch {
      if (!controller.signal.aborted) {
        setError('加载历史会话失败。');
      }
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

  const sendQuestion = async (rawQuestion: string, modeOverride?: AnswerMode) => {
    const q = rawQuestion.trim();
    if (!q || loading) return;
    const effectiveMode: AnswerMode = modeOverride ?? answerMode;
    if (!token) {
      setError(
        authLoading
          ? '正在检查登录态，请稍后再试。'
          : '当前未登录或登录态已过期，请先点击「登录」后再提问。',
      );
      return;
    }
    setError(null);
    setInput('');

    const userTurn: ChatTurn = { id: `u_${Date.now()}`, role: 'user', content: q };
    const assistantId = `a_${Date.now()}`;
    const startedAt = Date.now();
    const history = turns
      .filter((t) => !t.redacted)
      .slice(-4)
      .map((t) => ({ role: t.role, content: t.content }));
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
    let assistantReasoning = '';
    let assistantRetrievalMs: number | undefined;
    let assistantSteps: NonNullable<ChatTurn['steps']> = [];
    let latestMeta: {
      trace_id: string;
      citations: Citation[];
      top_score: number;
      refused: boolean;
      answer_source?: AnswerSource;
      suggested_docs?: SuggestedDoc[];
    } | null = null;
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
        {
          question: q,
          top_k: 5,
          answer_mode: effectiveMode,
          ...(projectId ? { project_id: projectId } : {}),
          ...(sidForSave ? { session_id: sidForSave } : { history }),
        },
        token,
        {
          onStatus: (status) => {
            if (typeof status.duration_ms === 'number') {
              assistantRetrievalMs = status.duration_ms;
            }
            const nextStep = {
              stage: status.stage,
              label: status.label,
              duration_ms: status.duration_ms,
              sources: status.sources,
            };
            if (
              !assistantSteps.some((s) => s.stage === status.stage && s.label === status.label)
            ) {
              assistantSteps = [...assistantSteps, nextStep];
            }
            setTurns((prev) =>
              prev.map((t) => {
                if (t.id !== assistantId) return t;
                const existing = (t.steps ?? []).filter((s) => s.stage !== 'preparing');
                if (existing.some((s) => s.stage === status.stage && s.label === status.label)) {
                  return t;
                }
                return {
                  ...t,
                  ...(typeof status.duration_ms === 'number' ? { retrievalMs: status.duration_ms } : {}),
                  steps: [...existing, nextStep],
                };
              }),
            );
          },
          onReasoning: (delta) => {
            assistantReasoning += delta;
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId ? { ...t, reasoning: `${t.reasoning ?? ''}${delta}` } : t,
              ),
            );
          },
          onMeta: (meta) => {
            latestMeta = {
              trace_id: meta.trace_id,
              citations: meta.citations,
              top_score: meta.top_score,
              refused: meta.refused,
              answer_source: meta.answer_source,
              suggested_docs: meta.suggested_docs ?? [],
            };
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId
                  ? {
                      ...t,
                      qa: {
                        trace_id: meta.trace_id,
                        refused: meta.refused,
                        answer_source: meta.answer_source,
                        model_used: meta.model_used || 'streaming...',
                        answer: '',
                        citations: meta.citations,
                        suggested_docs: meta.suggested_docs ?? [],
                        top_score: meta.top_score,
                      },
                    }
                  : t
              )
            );
            // 不在流式开始时自动弹出右侧原文抽屉，避免挤压阅读区；由用户点击引用角标/芯片按需打开
          },
          onDelta: (delta) => {
            assistantContent += delta;
            setTurns((prev) =>
              prev.map((t) => (t.id === assistantId ? { ...t, content: t.content + delta } : t))
            );
          },
          onDone: (done) => {
            const elapsedMs = done.total_ms ?? (Date.now() - startedAt);
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId && t.qa
                  ? {
                      ...t,
                      elapsedMs,
                      truncated: Boolean(done.truncated),
                      ...(typeof done.retrieval_ms === 'number' ? { retrievalMs: done.retrieval_ms } : {}),
                      qa: {
                        ...t.qa,
                        model_used: done.model_used,
                        refused: done.refused,
                        answer_source: done.answer_source ?? t.qa.answer_source,
                      },
                    }
                  : t
              )
            );
            // 被长度上限截断的半截回答仅在当前屏幕保留并提示，不作为完整结论写入持久化历史供后续多轮引用
            if (sidForSave && assistantContent.trim() && !done.truncated) {
              const retrievalMs = typeof done.retrieval_ms === 'number' ? done.retrieval_ms : assistantRetrievalMs;
              void apiJson(`/api/v1/qa/sessions/${encodeURIComponent(sidForSave)}/messages`, token, {
                method: 'POST',
                body: JSON.stringify({
                  role: 'assistant',
                  content: assistantContent,
                  citations: latestMeta?.citations ?? [],
                  trace_id: latestMeta?.trace_id ?? done.trace_id ?? null,
                  meta: {
                    refused: Boolean(done.refused),
                    answer_source: done.answer_source ?? latestMeta?.answer_source,
                    model_used: done.model_used,
                    top_score: latestMeta?.top_score ?? 0,
                    ...(typeof retrievalMs === 'number' ? { retrieval_ms: retrievalMs } : {}),
                    elapsed_ms: elapsedMs,
                    ...(assistantSteps.length > 0 ? { steps: assistantSteps } : {}),
                    ...(assistantReasoning ? { reasoning: assistantReasoning } : {}),
                    ...(latestMeta?.suggested_docs && latestMeta.suggested_docs.length > 0
                      ? { suggested_docs: latestMeta.suggested_docs }
                      : {}),
                  },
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
    const res = await fetchWithAuth('/api/v1/feedback', token, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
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
            {token && (
              <SessionHistoryPopover
                sessions={sessions}
                activeSessionId={activeSessionId}
                disabled={loading}
                onSelect={(sid) => void selectSession(sid)}
                onRename={async (sid, title) => {
                  try {
                    await apiJson(`/api/v1/qa/sessions/${encodeURIComponent(sid)}`, token, {
                      method: 'PATCH',
                      body: JSON.stringify({ title }),
                    });
                    setSessions((prev) => prev.map((s) => (s.id === sid ? { ...s, title } : s)));
                  } catch (err) {
                    setError('重命名会话失败。');
                    throw err;
                  }
                }}
                onDelete={async (targetId) => {
                  try {
                    await apiJson(`/api/v1/qa/sessions/${encodeURIComponent(targetId)}`, token, {
                      method: 'DELETE',
                    });
                    setSessions((prev) => prev.filter((s) => s.id !== targetId));
                    if (activeSessionId === targetId) {
                      setActiveSessionId('');
                      setTurns([]);
                      setActiveCitation(null);
                    }
                  } catch {
                    setError('删除会话失败。');
                  }
                }}
              />
            )}
            {(turns.length > 0 || activeSessionId) && (
              <button
                type="button"
                disabled={loading}
                onClick={() => {
                  // 取消正在加载的旧会话请求，防止切到新对话后被迟到响应覆写
                  sessionLoadRef.current?.abort();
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
                className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg bg-slate-900 px-2.5 text-xs font-medium text-white transition hover:bg-slate-800 disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" />
                新对话
              </button>
            )}
          </div>
        </div>
        {!token && !authLoading && (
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
              (() => {
                const isStreamingTurn =
                  loading &&
                  !t.elapsedMs &&
                  !t.qa?.model_used?.startsWith('policy') &&
                  t.id === turns[turns.length - 1]?.id;
                return (
              <div key={t.id} className="flex justify-start">
                <div
                  className={`max-w-[88%] rounded-2xl rounded-tl-sm border p-4 text-sm shadow-sm ${
                    t.qa?.refused
                      ? 'border-amber-200 bg-amber-50/80 text-amber-950'
                      : 'border-slate-200 bg-slate-50/70 text-slate-800'
                  }`}
                >
                  {t.steps && t.steps.length > 0 && (() => {
                    const isOpen = expandedSteps[t.id] ?? isStreamingTurn;
                    const lastStep = t.steps[t.steps.length - 1];
                    const sources = t.steps.flatMap((s) => s.sources ?? []);
                    const timingLabel =
                      typeof t.retrievalMs === 'number' && typeof t.elapsedMs === 'number'
                        ? `检索 ${(t.retrievalMs / 1000).toFixed(1)}s · 总计 ${(t.elapsedMs / 1000).toFixed(1)}s`
                        : typeof t.elapsedMs === 'number'
                          ? `${(t.elapsedMs / 1000).toFixed(1)}s`
                          : '';
                    const summaryText = isStreamingTurn
                      ? (isOpen ? '思考与检索中…' : lastStep.label)
                      : `${
                          t.qa?.answer_source === 'general_fallback'
                            ? '已完成检索 · AI 补充参考'
                            : t.qa?.refused
                              ? '已完成检索 · 安全拒答'
                              : `已完成检索 · 命中 ${t.qa?.citations.length ?? 0} 条依据`
                        }${
                          timingLabel ? ` · ${timingLabel}` : ''
                        }`;
                    return (
                      <div className="mb-2.5 rounded-xl border border-slate-200/80 bg-white/80 px-3 py-2 text-[11px] text-slate-600">
                        <button
                          type="button"
                          onClick={() => setExpandedSteps((prev) => ({ ...prev, [t.id]: !isOpen }))}
                          className="flex w-full items-center justify-between gap-2 text-left"
                        >
                          <span className="inline-flex min-w-0 items-center gap-1.5">
                            {isStreamingTurn ? (
                              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-500" />
                            ) : t.qa?.refused || t.qa?.answer_source === 'general_fallback' ? (
                              <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                            ) : (
                              <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                            )}
                            <span className="truncate font-medium tabular-nums">{summaryText}</span>
                          </span>
                          <ChevronDown className={`h-3.5 w-3.5 shrink-0 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                        </button>
                        {isOpen && (
                          <div className="mt-2 space-y-2 border-t border-slate-100 pt-2">
                            <ul className="space-y-1.5 text-[11px] text-slate-500">
                              {t.steps.map((step, i) => (
                                <li key={`${step.stage}-${i}`} className="flex items-start gap-1.5">
                                  {step.stage === 'retrieving' || step.stage === 'preparing' ? (
                                    <Database className="mt-0.5 h-3 w-3 shrink-0 text-indigo-500" />
                                  ) : step.stage === 'refused' ? (
                                    <ShieldAlert className="mt-0.5 h-3 w-3 shrink-0 text-amber-600" />
                                  ) : (
                                    <Sparkles className="mt-0.5 h-3 w-3 shrink-0 text-emerald-600" />
                                  )}
                                  <span className="flex-1">{step.label}</span>
                                  {typeof step.duration_ms === 'number' && (
                                    <span className="shrink-0 font-mono text-[10px] tabular-nums text-slate-400">
                                      {(step.duration_ms / 1000).toFixed(2)}s
                                    </span>
                                  )}
                                </li>
                              ))}
                            </ul>
                            {sources.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                                <span className="text-[10px] text-slate-400">命中文档：</span>
                                {sources.map((src) => (
                                  <WorkspaceDocumentLink
                                    key={src.document_id}
                                    documentId={src.document_id}
                                    onOpen={onOpenDocument}
                                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] text-slate-600 hover:border-indigo-300 hover:text-indigo-700"
                                  >
                                    <span>{src.document_id}</span>
                                    <span className="font-sans text-slate-400">· {formatAuthorityTier(src.authority_tier)}</span>
                                  </WorkspaceDocumentLink>
                                ))}
                              </div>
                            )}
                            {t.reasoning && (
                              <div className="rounded-lg border border-slate-200/70 bg-slate-50 px-2.5 py-2 font-mono text-[11px] leading-relaxed text-slate-600 whitespace-pre-wrap">
                                <div className="mb-1 font-sans text-[10px] font-medium text-slate-500">深度思考</div>
                                {t.reasoning}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })()}

                  {t.qa?.answer_source === 'general_fallback' && (
                    <div className="mb-2.5 flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-900">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                      <span>AI 参考建议 · 库内未找到直接依据，仅供参考，请核实后使用</span>
                    </div>
                  )}

                  {t.qa?.refused && (
                    <div className="mb-2 inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-800">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      证据不足或无权限 · 已安全拒答
                    </div>
                  )}

                  {t.truncated && (
                    <div className="mb-2 inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-medium text-amber-800">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      回答达到输出长度上限，可能未完整结束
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

                  {t.qa && t.qa.suggested_docs && t.qa.suggested_docs.length > 0 && (
                    <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-200/80 pt-2.5">
                      <span className="text-[11px] font-medium text-slate-500">可能相关参考：</span>
                      {t.qa.suggested_docs.map((doc) => (
                        <WorkspaceDocumentLink
                          key={doc.document_id}
                          documentId={doc.document_id}
                          onOpen={onOpenDocument}
                          className="inline-flex max-w-full items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-600 transition hover:border-indigo-300 hover:text-indigo-700"
                        >
                          <BookOpen className="h-3 w-3 shrink-0" />
                          <span className={`truncate max-w-[260px] ${doc.title ? '' : 'font-mono'}`}>
                            {doc.title || doc.document_id}
                          </span>
                          <span className="shrink-0 text-slate-400">· {formatAuthorityTier(doc.authority_tier)}</span>
                        </WorkspaceDocumentLink>
                      ))}
                    </div>
                  )}

                  {t.qa?.refused && !isStreamingTurn && (() => {
                    const idx = turns.findIndex((x) => x.id === t.id);
                    const prevUser = idx > 0 ? turns[idx - 1] : null;
                    if (!prevUser || prevUser.role !== 'user') return null;
                    return (
                      <div className="mt-2.5 border-t border-amber-200/70 pt-2.5">
                        <button
                          type="button"
                          disabled={loading}
                          onClick={() => void sendQuestion(prevUser.content, 'hybrid')}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-medium text-amber-900 transition hover:bg-amber-100 disabled:opacity-50"
                        >
                          <Sparkles className="h-3 w-3 text-amber-600" />
                          让 AI 给出参考建议
                        </button>
                      </div>
                    );
                  })()}

                  {t.qa && !isStreamingTurn && (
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
                          {onSaveAsKnowledge && t.qa.answer_source !== 'general_fallback' && (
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
                );
              })()
            )
          )}

          {loading && !(turns[turns.length - 1]?.role === 'assistant' && turns[turns.length - 1]?.steps?.length) && (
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
          className="border-t border-slate-100 bg-slate-50/50 p-3.5"
        >
          <div className="rounded-2xl border border-slate-300 bg-white px-3.5 pt-2.5 pb-2 shadow-xs transition focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-100">
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                // 兼容中文输入法（isComposing / keyCode 229），避免拼音选词按回车误发消息
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                  e.preventDefault();
                  void sendQuestion(input);
                }
              }}
              placeholder="输入问题，支持多轮追问（Shift+Enter 换行）…"
              className="kb-thin-scroll block max-h-[160px] min-h-[28px] w-full resize-none overflow-y-auto border-0 bg-transparent text-sm leading-relaxed text-slate-900 placeholder:text-slate-400 focus:outline-none"
            />
            <div className="mt-2 flex items-center justify-between gap-2">
              <div
                role="group"
                aria-label="回答模式"
                className="inline-flex shrink-0 items-center rounded-lg bg-slate-100 p-0.5"
              >
                <button
                  type="button"
                  aria-pressed={answerMode === 'strict'}
                  title="仅查知识库：只依据库内文档回答，无据必拒"
                  onClick={() => changeAnswerMode('strict')}
                  className={`h-7 whitespace-nowrap rounded-md px-2.5 text-[11px] font-medium transition ${
                    answerMode === 'strict'
                      ? 'bg-white text-slate-900 shadow-xs'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  仅查知识库
                </button>
                <button
                  type="button"
                  aria-pressed={answerMode === 'hybrid'}
                  title="智能解答：优先查库，未命中时由 AI 给出参考建议"
                  onClick={() => changeAnswerMode('hybrid')}
                  className={`h-7 whitespace-nowrap rounded-md px-2.5 text-[11px] font-medium transition ${
                    answerMode === 'hybrid'
                      ? 'bg-white text-slate-900 shadow-xs'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  智能解答
                </button>
              </div>
              <div className="flex items-center gap-2.5">
                <span className="hidden text-[11px] text-slate-400 sm:inline">
                  Enter 发送 · Shift+Enter 换行
                </span>
                {loading ? (
                  <button
                    type="button"
                    onClick={() => abortRef.current?.abort()}
                    className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-rose-600 px-3 text-xs font-medium text-white hover:bg-rose-700"
                  >
                    <Square className="h-3 w-3" />
                    停止
                  </button>
                ) : (
                  <button
                    type="submit"
                    disabled={!input.trim()}
                    className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" />
                    提问
                  </button>
                )}
              </div>
            </div>
          </div>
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
              aria-label="关闭证据抽屉"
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
              {activeCitation.document_version != null && (
                <span className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-slate-600">
                  v{activeCitation.document_version}
                </span>
              )}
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
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 leading-relaxed text-slate-700">
              <SimpleMarkdown content={activeCitation.snippet} />
            </div>
          </div>
        </aside>
      )}
    </div>
  );
}
