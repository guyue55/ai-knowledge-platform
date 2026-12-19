/** 统一前端 API 类型与鉴权请求封装（Bearer OIDC Token 注入与错误归一化）。 */

export interface Citation {
  document_id: string;
  chunk_id: string;
  authority_tier: string;
  source_url: string;
  snippet: string;
}

export interface QAResponse {
  trace_id: string;
  refused: boolean;
  model_used?: string;
  answer: string;
  citations: Citation[];
  top_score: number;
}

export interface ProjectItem {
  id: string;
  name: string;
  is_public: boolean;
}

export interface DocumentItem {
  id: string;
  title: string;
  project_id: string;
  status: string;
  authority_tier: string;
  current_version: number;
  source_system: string;
  ingest_mode: string;
  source_url: string;
  updated_at: string | null;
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

export async function apiJson<T>(
  path: string,
  token: string | undefined,
  init: RequestInit = {}
): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init.headers as Record<string, string>) || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`HTTP ${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}
