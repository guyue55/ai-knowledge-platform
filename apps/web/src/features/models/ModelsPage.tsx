import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  DatabaseZap,
  Loader2,
  PlugZap,
  RefreshCw,
  Save,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { apiJson } from '../../api/client';

type ModelType = 'llm' | 'embedding' | 'rerank' | 'ocr';
type ProviderType =
  | 'openai_compatible'
  | 'openai_responses'
  | 'ollama'
  | 'anthropic'
  | 'rerank_http'
  | 'huggingface_tei'
  | 'mineru_http';

const PROTOCOL_OPTIONS: Record<
  ModelType,
  { value: ProviderType; label: string; desc: string; placeholder: string }[]
> = {
  llm: [
    {
      value: 'openai_compatible',
      label: 'OpenAI Chat 兼容',
      desc: '调用 /chat/completions；兼容 DeepSeek、通义、智谱、硅基流动、vLLM、LiteLLM 及 Ollama /v1。',
      placeholder: 'https://api.openai.com/v1',
    },
    {
      value: 'openai_responses',
      label: 'OpenAI Responses',
      desc: '调用 /responses；用于新版 OpenAI 推理/工具接口及支持 Responses API 的网关。',
      placeholder: 'https://api.openai.com/v1',
    },
    {
      value: 'anthropic',
      label: 'Anthropic Messages',
      desc: '调用 /v1/messages（x-api-key）；用于 Claude 官方及原生兼容接口。',
      placeholder: 'https://api.anthropic.com',
    },
    {
      value: 'ollama',
      label: 'Ollama 本地服务',
      desc: '调用 /v1/chat/completions，获取模型列表走 /api/tags（免 Key）。',
      placeholder: 'http://127.0.0.1:11434/v1',
    },
  ],
  embedding: [
    {
      value: 'openai_compatible',
      label: 'OpenAI Embeddings 兼容',
      desc: '调用 /embeddings；兼容 OpenAI、通义、硅基流动、vLLM 及本地 ONNX 服务。',
      placeholder: 'http://127.0.0.1:11435/v1',
    },
    {
      value: 'ollama',
      label: 'Ollama Embeddings',
      desc: '调用 /v1/embeddings，获取模型列表走 /api/tags（免 Key）。',
      placeholder: 'http://127.0.0.1:11434/v1',
    },
  ],
  rerank: [
    {
      value: 'rerank_http',
      label: '通用 Rerank（Cohere / Jina）',
      desc: '调用 /rerank（documents 字段）；兼容 Cohere、Jina、本地 ONNX Reranker。',
      placeholder: 'http://127.0.0.1:11435',
    },
    {
      value: 'huggingface_tei',
      label: 'HuggingFace TEI Rerank',
      desc: '调用 /rerank（texts 字段，返回数组）；用于 Text Embeddings Inference 服务。',
      placeholder: 'http://127.0.0.1:8088',
    },
  ],
  ocr: [
    {
      value: 'mineru_http',
      label: '自建 MinerU / 外部 OCR（/file_parse）',
      desc: '仅在上传扫描件 PDF 或图片时调用 POST /file_parse；留空或关闭则安全拒绝并提示。',
      placeholder: 'http://127.0.0.1:8090',
    },
  ],
};

interface ModelDiscoverResult {
  supported: boolean;
  models: string[];
  detail: string;
}

interface ModelConfigItem {
  model_type: ModelType;
  provider: ProviderType;
  base_url: string;
  model_name: string;
  has_api_key: boolean;
  api_key_masked: string;
  dimensions: number;
  enabled: boolean;
  source: 'tenant_db' | 'env' | 'fallback';
}

interface IndexStat {
  embedding_model: string;
  embedding_version: string;
  chunk_count: number;
  matches_active: boolean;
}

interface ModelConfigResponse {
  tenant_id: string;
  models: Record<ModelType, ModelConfigItem>;
  index_stats: IndexStat[];
  stale_chunks: number;
}

interface ModelTestResult {
  ok: boolean;
  latency_ms: number;
  detail: string;
  raw_dimension?: number;
  indexed_dimension?: number;
}

interface FormState {
  provider: ProviderType;
  base_url: string;
  model_name: string;
  api_key: string;
  clear_api_key: boolean;
  enabled: boolean;
}

const MODEL_META: Record<
  ModelType,
  {
    title: string;
    subtitle: string;
    presets: { label: string; provider: ProviderType; base_url: string; model_name: string }[];
  }
> = {
  llm: {
    title: '对话生成模型（LLM）',
    subtitle: '用于知识问答、流式回答与总结，兼容所有 OpenAI Chat Completions 接口。',
    presets: [
      {
        label: '本地免 Key 网关 (DeepSeek)',
        provider: 'openai_compatible',
        base_url: 'http://127.0.0.1:10100/v1',
        model_name: 'dsh-account/deepseek-flash',
      },
      {
        label: '本地 Docker Ollama',
        provider: 'ollama',
        base_url: 'http://127.0.0.1:11434/v1',
        model_name: 'qwen3:4b',
      },
      {
        label: 'Anthropic Claude',
        provider: 'anthropic',
        base_url: 'https://api.anthropic.com',
        model_name: 'claude-sonnet-4-20250514',
      },
      {
        label: '通义千问 (百炼兼容)',
        provider: 'openai_compatible',
        base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        model_name: 'qwen-plus',
      },
      {
        label: '硅基流动 (SiliconFlow)',
        provider: 'openai_compatible',
        base_url: 'https://api.siliconflow.cn/v1',
        model_name: 'deepseek-ai/DeepSeek-V3',
      },
    ],
  },
  embedding: {
    title: '向量检索模型（Embedding）',
    subtitle: '用于知识库语义搜索，兼容 Ollama 与 OpenAI 接口，自动对齐 768 维向量索引。',
    presets: [
      {
        label: 'Docker 本地 ONNX · Jina 中英双语 768 维',
        provider: 'openai_compatible',
        base_url: 'http://127.0.0.1:11435/v1',
        model_name: 'jinaai/jina-embeddings-v2-base-zh',
      },
      {
        label: 'Docker Ollama · Qwen3-Embedding-0.6B',
        provider: 'ollama',
        base_url: 'http://127.0.0.1:11434/v1',
        model_name: 'qwen3-embedding:0.6b',
      },
    ],
  },
  rerank: {
    title: '结果重排模型（Rerank）',
    subtitle: '仅对当前用户有权查看的候选结果进行智能重排；兼容本地服务、TEI、Cohere 等接口。',
    presets: [
      {
        label: 'Docker 本地 Reranker · BGE-Reranker-Base (MIT)',
        provider: 'rerank_http',
        base_url: 'http://127.0.0.1:11435',
        model_name: 'BAAI/bge-reranker-base',
      },
      {
        label: 'Docker 本地 Reranker · Jina 多语言 v2',
        provider: 'rerank_http',
        base_url: 'http://127.0.0.1:11435',
        model_name: 'jinaai/jina-reranker-v2-base-multilingual',
      },
      {
        label: 'HuggingFace TEI Rerank',
        provider: 'huggingface_tei',
        base_url: 'http://127.0.0.1:8088',
        model_name: 'BAAI/bge-reranker-large',
      },
    ],
  },
  ocr: {
    title: '文档 OCR / 扫描件解析（MinerU）',
    subtitle: '用于扫描件 PDF 与图片 OCR，保存后实时生效（无需重启 API）；普通文字 PDF/DOCX 仍走轻量本地解析。',
    presets: [
      {
        label: '自建 MinerU HTTP 服务',
        provider: 'mineru_http',
        base_url: 'http://127.0.0.1:8090',
        model_name: 'mineru',
      },
    ],
  },
};

const SOURCE_BADGE: Record<ModelConfigItem['source'], { label: string; cls: string }> = {
  tenant_db: { label: '界面配置已生效', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-200' },
  env: { label: '环境变量默认', cls: 'bg-indigo-50 text-indigo-700 ring-indigo-200' },
  fallback: { label: '内置默认模式', cls: 'bg-slate-100 text-slate-600 ring-slate-200' },
};

export function ModelsPage({ token }: { token?: string }) {
  const [data, setData] = useState<ModelConfigResponse | null>(null);
  const [forms, setForms] = useState<Record<ModelType, FormState>>({
    llm: { provider: 'openai_compatible', base_url: '', model_name: '', api_key: '', clear_api_key: false, enabled: true },
    embedding: { provider: 'ollama', base_url: '', model_name: '', api_key: '', clear_api_key: false, enabled: true },
    rerank: { provider: 'rerank_http', base_url: '', model_name: '', api_key: '', clear_api_key: false, enabled: true },
    ocr: { provider: 'mineru_http', base_url: '', model_name: 'mineru', api_key: '', clear_api_key: false, enabled: false },
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<ModelType | null>(null);
  const [testing, setTesting] = useState<ModelType | null>(null);
  const [discovering, setDiscovering] = useState<ModelType | null>(null);
  const [discovered, setDiscovered] = useState<Partial<Record<ModelType, ModelDiscoverResult>>>({});
  const [testResults, setTestResults] = useState<Partial<Record<ModelType, ModelTestResult>>>({});
  const [saveNotice, setSaveNotice] = useState<Partial<Record<ModelType, string>>>({});
  const [reindexing, setReindexing] = useState(false);
  const [selectedType, setSelectedType] = useState<ModelType>('llm');
  const [reindexMsg, setReindexMsg] = useState<string | null>(null);

  const operationBusy = loading || saving !== null || testing !== null || discovering !== null || reindexing;
  const savedEmbedding = data?.models.embedding;
  const embedding = forms.embedding;
  // 重建读取服务端已保存配置，不能把表单草稿当成重建目标。
  const embeddingDirty = Boolean(savedEmbedding && (
    embedding.provider !== savedEmbedding.provider || embedding.base_url.trim() !== savedEmbedding.base_url ||
    embedding.model_name.trim() !== savedEmbedding.model_name || embedding.enabled !== savedEmbedding.enabled ||
    embedding.api_key.trim() || embedding.clear_api_key
  ));
  const canReindex = Boolean(savedEmbedding && !operationBusy && !embeddingDirty);


  const loadConfigs = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiJson<ModelConfigResponse>('/api/v1/models/config', token);
      setData(res);
      setForms({
        llm: {
          provider: res.models.llm.provider,
          base_url: res.models.llm.base_url,
          model_name: res.models.llm.model_name,
          api_key: '',
          clear_api_key: false,
          enabled: res.models.llm.enabled,
        },
        embedding: {
          provider: res.models.embedding.provider,
          base_url: res.models.embedding.base_url,
          model_name: res.models.embedding.model_name,
          api_key: '',
          clear_api_key: false,
          enabled: res.models.embedding.enabled,
        },
        rerank: {
          provider: res.models.rerank.provider,
          base_url: res.models.rerank.base_url,
          model_name: res.models.rerank.model_name,
          api_key: '',
          clear_api_key: false,
          enabled: res.models.rerank.enabled,
        },
        ocr: res.models.ocr
          ? {
              provider: res.models.ocr.provider,
              base_url: res.models.ocr.base_url,
              model_name: res.models.ocr.model_name,
              api_key: '',
              clear_api_key: false,
              enabled: res.models.ocr.enabled,
            }
          : { provider: 'mineru_http', base_url: '', model_name: 'mineru', api_key: '', clear_api_key: false, enabled: false },
      });
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadConfigs();
  }, [loadConfigs]);

  const updateField = <K extends keyof FormState>(mt: ModelType, key: K, value: FormState[K]) => {
    setForms((prev) => ({
      ...prev,
      [mt]: { ...prev[mt], [key]: value },
    }));
    setSaveNotice((prev) => ({ ...prev, [mt]: undefined }));
    setTestResults((prev) => ({ ...prev, [mt]: undefined }));
    if (key === 'provider' || key === 'base_url' || key === 'api_key') {
      setDiscovered((prev) => ({ ...prev, [mt]: undefined }));
    }
  };

  const handleDiscover = async (mt: ModelType) => {
    if (!token || operationBusy || !data) return;
    const f = forms[mt];
    setDiscovering(mt);
    setDiscovered((prev) => ({ ...prev, [mt]: undefined }));
    try {
      const res = await apiJson<ModelDiscoverResult>('/api/v1/models/discover', token, {
        method: 'POST',
        body: JSON.stringify({
          model_type: mt,
          provider: f.provider,
          base_url: f.base_url,
          api_key: f.api_key || null,
        }),
      });
      setDiscovered((prev) => ({ ...prev, [mt]: res }));
    } catch (e) {
      setDiscovered((prev) => ({
        ...prev,
        [mt]: { supported: false, models: [], detail: e instanceof Error ? e.message : String(e) },
      }));
    } finally {
      setDiscovering(null);
    }
  };

  const handleTest = async (mt: ModelType) => {
    if (!token || operationBusy || !data) return;
    const f = forms[mt];
    setTesting(mt);
    setTestResults((prev) => ({ ...prev, [mt]: undefined }));
    try {
      const res = await apiJson<ModelTestResult>('/api/v1/models/test', token, {
        method: 'POST',
        body: JSON.stringify({
          model_type: mt,
          provider: f.provider,
          base_url: f.base_url,
          model_name: f.model_name,
          api_key: f.api_key || null,
        }),
      });
      setTestResults((prev) => ({ ...prev, [mt]: res }));
    } catch (e) {
      setTestResults((prev) => ({
        ...prev,
        [mt]: { ok: false, latency_ms: 0, detail: e instanceof Error ? e.message : String(e) },
      }));
    } finally {
      setTesting(null);
    }
  };

  const handleSave = async (mt: ModelType) => {
    if (!token || operationBusy || !data) return;
    const f = forms[mt];
    setSaving(mt);
    setError(null);
    try {
      await apiJson(`/api/v1/models/config/${mt}`, token, {
        method: 'PUT',
        body: JSON.stringify({
          provider: f.provider,
          base_url: f.base_url,
          model_name: f.model_name,
          api_key: f.api_key || null,
          clear_api_key: f.clear_api_key,
          dimensions: 768,
          enabled: f.enabled,
        }),
      });
      setSaveNotice((prev) => ({ ...prev, [mt]: '已保存并热生效（无需重启服务）' }));
      await loadConfigs();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(null);
    }
  };

  const handleReindex = async () => {
    if (!token || !canReindex) return;
    setReindexing(true);
    setReindexMsg(null);
    setError(null);
    try {
      const res = await apiJson<{
        embedding_model: string;
        total_chunks: number;
        updated_chunks: number;
        latency_ms: number;
      }>('/api/v1/models/reindex', token, { method: 'POST' });
      setReindexMsg(
        `重建结果：使用 ${res.embedding_model}，扫描 ${res.total_chunks} 条知识片段，更新 ${res.updated_chunks} 条（耗时 ${res.latency_ms} ms）。`
      );
      await loadConfigs();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setReindexing(false);
    }
  };

  if (!token) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        请先登录账号，以管理当前租户的模型与服务配置。
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            <Cpu className="h-5 w-5 text-indigo-600" />
            模型与服务热配置
          </h1>
          <p className="mt-1 text-xs text-slate-500">
            无需修改代码或重启服务：随时切换对话（LLM）、向量（Embedding）和重排（Rerank）服务地址与模型，按租户安全隔离并写入审计日志。
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadConfigs()}
          disabled={operationBusy}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          刷新状态
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          操作异常：{error}
        </div>
      )}

      {/* 向量索引状态与一键重建面板 */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <DatabaseZap className="h-4 w-4 text-indigo-600" />
              当前租户向量索引分布
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              重建使用服务端已保存的向量模型。检索只使用配置匹配的索引。
            </p>
          </div>
          <button
            type="button"
            onClick={() => void handleReindex()}
            disabled={!canReindex}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white shadow-xs hover:bg-indigo-700 disabled:opacity-60"
          >
            {reindexing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            {reindexing ? '正在重建索引…' : '一键重建向量索引'}
          </button>
        </div>

        {embeddingDirty && <p role="status" className="mt-3 text-sm text-amber-800">
          向量模型有未保存的修改。保存或刷新配置后才能重建。
        </p>}

        {data && data.stale_chunks > 0 && (
          <div className="mt-3 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
            <span>
              检测到 <strong>{data.stale_chunks}</strong> 条知识片段仍使用旧向量模型，建议点击上方「一键重建向量索引」，完成后核对索引分布。
            </span>
          </div>
        )}

        {reindexMsg && (
          <div className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>{reindexMsg}</span>
          </div>
        )}

        <div className="mt-3 flex flex-wrap gap-2">
          {data?.index_stats.length ? (
            data.index_stats.map((st) => (
              <div
                key={`${st.embedding_model}-${st.embedding_version}`}
                className={`inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs ${
                  st.matches_active
                    ? 'border-emerald-200 bg-emerald-50/70 text-emerald-800'
                    : 'border-slate-200 bg-slate-50 text-slate-600'
                }`}
              >
                <span className="font-mono font-medium">{st.embedding_model}</span>
                <span className="text-[10px] opacity-70">{st.embedding_version}</span>
                <span className="rounded-md bg-white px-1.5 py-0.5 font-mono text-[11px] font-semibold">
                  {st.chunk_count} 条
                </span>
              </div>
            ))
          ) : (
            <span className="text-xs text-slate-400">暂无知识片段</span>
          )}
        </div>
      </div>

      {/* 左侧模型类型切页 + 右侧清爽单列宽表单（参考 WeKnora SettingsModalShell 布局） */}
      <div className="grid grid-cols-1 gap-5 md:grid-cols-[220px_1fr]">
        <nav className="flex flex-row md:flex-col gap-1.5 rounded-2xl border border-slate-200/80 bg-white p-2 shadow-xs h-fit">
          {(['llm', 'embedding', 'rerank', 'ocr'] as ModelType[]).map((mt) => {
            const meta = MODEL_META[mt];
            const serverCfg = data?.models[mt];
            const active = selectedType === mt;
            const badge = serverCfg ? SOURCE_BADGE[serverCfg.source] : SOURCE_BADGE.fallback;
            return (
              <button
                key={mt}
                type="button"
                onClick={() => setSelectedType(mt)}
                className={`flex flex-1 md:flex-none flex-col items-start gap-1 rounded-xl px-3 py-2.5 text-left transition ${
                  active ? 'bg-indigo-50 text-indigo-900 ring-1 ring-indigo-200/70' : 'text-slate-600 hover:bg-slate-50'
                }`}
              >
                <span className="text-xs font-semibold truncate w-full">{meta.title}</span>
                <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ring-1 ${badge.cls}`}>
                  {badge.label}
                </span>
              </button>
            );
          })}
        </nav>

        {([selectedType] as ModelType[]).map((mt) => {
          const meta = MODEL_META[mt];
          const form = forms[mt];
          const serverCfg = data?.models[mt];
          const badge = serverCfg ? SOURCE_BADGE[serverCfg.source] : SOURCE_BADGE.fallback;
          const tRes = testResults[mt];
          const notice = saveNotice[mt];

          return (
            <fieldset key={mt} disabled={operationBusy || !data} className="min-w-0 flex flex-col justify-between rounded-2xl border border-slate-200/80 bg-white p-6 shadow-xs">
              <div className="space-y-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900">{meta.title}</h3>
                    <p className="mt-1 text-xs leading-relaxed text-slate-500">{meta.subtitle}</p>
                  </div>
                  <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-[10px] font-medium ring-1 ${badge.cls}`}>
                    {badge.label}
                  </span>
                </div>

                {/* 快捷预设 */}
                <div className="flex flex-wrap gap-1.5">
                  {meta.presets.map((p) => (
                    <button
                      key={p.label}
                      type="button"
                      onClick={() => {
                        setTestResults((prev) => ({ ...prev, [mt]: undefined }));
                        setSaveNotice((prev) => ({ ...prev, [mt]: undefined }));
                        setDiscovered((prev) => ({ ...prev, [mt]: undefined }));
                        setForms((prev) => ({
                          ...prev,
                          [mt]: {
                            ...prev[mt],
                            provider: p.provider,
                            base_url: p.base_url,
                            model_name: p.model_name,
                            enabled: true,
                          },
                        }));
                      }}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-600 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                    >
                      填入：{p.label}
                    </button>
                  ))}
                </div>

                <div className="space-y-3 text-xs">
                  <div className="flex items-center justify-between">
                    <label className="font-medium text-slate-700">启用状态</label>
                    <label className="inline-flex cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={form.enabled}
                        onChange={(e) => updateField(mt, 'enabled', e.target.checked)}
                        className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                      />
                      <span className="text-slate-600">{form.enabled ? '已启用' : '已禁用（走降级）'}</span>
                    </label>
                  </div>

                  <div>
                    <label className="mb-1 block font-medium text-slate-700">协议类型</label>
                    <select
                      value={form.provider}
                      onChange={(e) => updateField(mt, 'provider', e.target.value as ProviderType)}
                      className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:border-indigo-400"
                    >
                      {PROTOCOL_OPTIONS[mt].map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                      {(PROTOCOL_OPTIONS[mt].find((opt) => opt.value === form.provider) ?? PROTOCOL_OPTIONS[mt][0]).desc}
                    </p>
                  </div>

                  <div>
                    <label className="mb-1 block font-medium text-slate-700">服务地址（Base URL）</label>
                    <input
                      value={form.base_url}
                      onChange={(e) => updateField(mt, 'base_url', e.target.value)}
                      placeholder={(PROTOCOL_OPTIONS[mt].find((opt) => opt.value === form.provider) ?? PROTOCOL_OPTIONS[mt][0]).placeholder}
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs text-slate-800 outline-none focus:border-indigo-400"
                    />
                  </div>

                  <div>
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <label className="font-medium text-slate-700">
                        {mt === 'ocr' ? '服务标识（例如 mineru）' : '模型名称（支持手填或自动获取）'}
                      </label>
                      {mt !== 'ocr' && (
                        <button
                          type="button"
                          disabled={operationBusy || !form.base_url.trim()}
                          onClick={() => void handleDiscover(mt)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50"
                        >
                          {discovering === mt ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <RefreshCw className="h-3 w-3" />
                          )}
                          获取模型列表
                        </button>
                      )}
                    </div>
                    <input
                      list={`models-datalist-${mt}`}
                      value={form.model_name}
                      onChange={(e) => updateField(mt, 'model_name', e.target.value)}
                      placeholder={
                        mt === 'llm'
                          ? '例如 deepseek-chat 或 gpt-5-mini'
                          : mt === 'embedding'
                            ? '例如 qwen3-embedding:0.6b'
                            : mt === 'ocr'
                              ? '例如 mineru'
                              : '例如 BAAI/bge-reranker-base'
                      }
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs text-slate-800 outline-none focus:border-indigo-400"
                    />
                    <datalist id={`models-datalist-${mt}`}>
                      {(discovered[mt]?.models ?? []).map((name) => (
                        <option key={name} value={name} />
                      ))}
                    </datalist>
                    {discovered[mt] && (
                      <div className="mt-1.5 space-y-1.5">
                        <div className={`text-[11px] ${discovered[mt]!.supported ? 'text-emerald-700' : 'text-amber-700'}`}>
                          {discovered[mt]!.detail}
                        </div>
                        {discovered[mt]!.models.length > 0 && (
                          <div className="flex max-h-24 flex-wrap gap-1 overflow-y-auto">
                            {discovered[mt]!.models.slice(0, 30).map((name) => (
                              <button
                                key={name}
                                type="button"
                                onClick={() => updateField(mt, 'model_name', name)}
                                className={`rounded-md border px-2 py-0.5 font-mono text-[10px] transition ${
                                  form.model_name === name
                                    ? 'border-indigo-400 bg-indigo-50 text-indigo-700'
                                    : 'border-slate-200 bg-white text-slate-600 hover:border-indigo-300 hover:text-indigo-700'
                                }`}
                              >
                                {name}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  <div>
                    <div className="mb-1 flex items-center justify-between">
                      <label className="font-medium text-slate-700">API Key（本地服务可留空）</label>
                      {serverCfg?.has_api_key && (
                        <span className="font-mono text-[10px] text-slate-400">已存：{serverCfg.api_key_masked}</span>
                      )}
                    </div>
                    <input
                      type="password"
                      value={form.api_key}
                      onChange={(e) => updateField(mt, 'api_key', e.target.value)}
                      placeholder={serverCfg?.has_api_key ? '留空保持当前已保存 Key 不变' : '可选，免 Key 服务留空即可'}
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs text-slate-800 outline-none focus:border-indigo-400"
                    />
                    {serverCfg?.has_api_key && (
                      <label className="mt-1.5 inline-flex items-center gap-1.5 text-[11px] text-slate-500">
                        <input
                          type="checkbox"
                          checked={form.clear_api_key}
                          onChange={(e) => updateField(mt, 'clear_api_key', e.target.checked)}
                          className="rounded border-slate-300"
                        />
                        保存时清空已存 API Key
                      </label>
                    )}
                  </div>
                </div>

                {tRes && (
                  <div
                    className={`flex items-start gap-2 rounded-xl border px-3 py-2 text-xs ${
                      tRes.ok
                        ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                        : 'border-rose-200 bg-rose-50 text-rose-800'
                    }`}
                  >
                    {tRes.ok ? (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                    ) : (
                      <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
                    )}
                    <div className="min-w-0 break-all">
                      <div>{tRes.detail}</div>
                      {tRes.latency_ms > 0 && <div className="mt-0.5 text-[10px] opacity-75">耗时 {tRes.latency_ms} ms</div>}
                    </div>
                  </div>
                )}

                {notice && (
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
                    {notice}
                  </div>
                )}
              </div>

              <div className="mt-4 flex items-center gap-2 border-t border-slate-100 pt-4">
                <button
                  type="button"
                  onClick={() => void handleTest(mt)}
                  disabled={testing === mt}
                  className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  {testing === mt ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <PlugZap className="h-3.5 w-3.5" />}
                  测试连接
                </button>
                <button
                  type="button"
                  onClick={() => void handleSave(mt)}
                  disabled={saving === mt}
                  className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-3 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  {saving === mt ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  保存热生效
                </button>
              </div>
            </fieldset>
          );
        })}
      </div>
    </div>
  );
}
