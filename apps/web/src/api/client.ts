/** 统一前端 API 类型与鉴权请求封装（Bearer OIDC Token 注入与错误归一化）。 */

export type AnswerMode = 'strict' | 'hybrid';
export type AnswerSource = 'knowledge_base' | 'general_fallback' | 'none';

export interface SuggestedDoc {
  document_id: string;
  title?: string;
  document_version?: number | null;
  authority_tier: string;
  snippet: string;
}

export interface Citation {
  document_id: string;
  chunk_id: string;
  document_version?: number;
  authority_tier: string;
  source_url: string;
  snippet: string;
}

export interface QAResponse {
  trace_id: string;
  refused: boolean;
  answer_source?: AnswerSource;
  model_used?: string;
  answer: string;
  citations: Citation[];
  suggested_docs?: SuggestedDoc[];
  top_score: number;
}

export interface ProjectItem {
  id: string;
  name: string;
  description?: string;
  is_public: boolean;
  doc_count?: number;
}

export interface FolderItem {
  id: string;
  project_id: string;
  parent_id: string | null;
  name: string;
  created_at: string | null;
}

export interface DocumentItem {
  id: string;
  title: string;
  project_id: string;
  folder_id?: string | null;
  status: string;
  authority_tier: string;
  current_version: number;
  source_system: string;
  external_id?: string;
  ingest_mode: string;
  source_url: string;
  updated_at: string | null;
}

export interface DocumentDetail {
  id: string;
  title: string;
  project_id: string;
  authority_tier: string;
  current_version: number;
  external_id: string;
  ingest_mode: string;
  overview_l1?: string;
  focused_chunk?: { id: string; heading_path: string; content: string } | null;
  content: string;
}

export interface ProjectMember {
  user_id: string;
  relation: 'viewer' | 'editor' | 'admin';
}

export interface AuditEventItem {
  id: string;
  actor_id: string;
  action: string;
  resource_type: string;
  resource_id: string;
  detail: Record<string, unknown> | null;
  created_at: string | null;
}

export interface ReviewItem {
  id: string;
  document_id: string;
  candidate_generation: number;
  reason: string;
  status: string;
  reviewer_id: string | null;
  created_at: string | null;
}

export interface AnalyticsResponse {
  metric: string;
  total_records: number;
  sql_validated: boolean;
  series: { label: string; count: number }[];
}

let tokenRefresher: (() => Promise<string | null>) | null = null;
let inflightRefresh: Promise<string | null> | null = null;

/** 注册 OIDC 无感续期函数（配合 Single-Flight 单飞锁避免并发 401 竞态刷新 RT）。 */
export function registerTokenRefresher(fn: (() => Promise<string | null>) | null): void {
  tokenRefresher = fn;
}

async function refreshTokenOnce(): Promise<string | null> {
  if (!tokenRefresher) return null;
  if (!inflightRefresh) {
    inflightRefresh = tokenRefresher()
      .catch(() => null)
      .finally(() => {
        inflightRefresh = null;
      });
  }
  return inflightRefresh;
}

/** 带 Bearer 鉴权与 401 单飞静默续期重试的统一 fetch 封装（供 JSON、SSE、FormData、Blob 共用）。 */
export async function fetchWithAuth(
  path: string,
  token: string | undefined,
  init: RequestInit = {}
): Promise<Response> {
  const send = (tok: string | undefined) => {
    const headers = new Headers(init.headers);
    if (tok) {
      headers.set('Authorization', `Bearer ${tok}`);
    }
    return fetch(path, { ...init, headers });
  };
  let res = await send(token);
  if (res.status === 401 && token) {
    const fresh = await refreshTokenOnce();
    if (fresh && fresh !== token) {
      res = await send(fresh);
    }
  }
  if (res.status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('ai-kb:unauthorized'));
  }
  return res;
}

export async function apiJson<T>(
  path: string,
  token: string | undefined,
  init: RequestInit = {}
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await fetchWithAuth(path, token, { ...init, headers });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`HTTP ${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}

export interface QAStreamCallbacks {
  onStatus?: (status: {
    stage: string;
    label: string;
    citation_count?: number;
    top_score?: number;
    duration_ms?: number;
    sources?: { document_id: string; authority_tier: string }[];
  }) => void;
  onReasoning?: (delta: string) => void;
  onMeta: (meta: {
    trace_id: string;
    refused: boolean;
    answer_source?: AnswerSource;
    model_used: string;
    top_score: number;
    citations: Citation[];
    suggested_docs?: SuggestedDoc[];
  }) => void;
  onDelta: (delta: string) => void;
  onDone: (done: {
    trace_id: string;
    refused: boolean;
    answer_source?: AnswerSource;
    model_used: string;
    truncated?: boolean;
    retrieval_ms?: number;
    total_ms?: number;
  }) => void;
}

/** 消费 /api/v1/qa/stream 的 SSE 增量流，支持 AbortSignal 随时中断。 */
export async function streamQA(
  payload: {
    question: string;
    top_k?: number;
    project_id?: string;
    session_id?: string;
    history?: { role: string; content: string }[];
    answer_mode?: AnswerMode;
  },
  token: string | undefined,
  callbacks: QAStreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetchWithAuth('/api/v1/qa/stream', token, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });
  if (!res.ok || !res.body) {
    const detail = await res.text();
    throw new Error(`HTTP ${res.status}: ${detail}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split('\n\n');
    buffer = frames.pop() ?? '';
    for (const frame of frames) {
      let eventName = 'message';
      const dataLines: string[] = [];
      for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) eventName = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
      }
      if (dataLines.length === 0) continue;
      const parsed = JSON.parse(dataLines.join('\n'));
      if (eventName === 'status') callbacks.onStatus?.(parsed);
      else if (eventName === 'reasoning') callbacks.onReasoning?.(parsed.content || '');
      else if (eventName === 'meta') callbacks.onMeta(parsed);
      else if (eventName === 'delta') callbacks.onDelta(parsed.content || '');
      else if (eventName === 'done') callbacks.onDone(parsed);
    }
  }
}
