import { useCallback, useEffect, useState } from 'react';
import { Check, Copy, KeyRound, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { apiJson, type ProjectItem } from '../../api/client';
import { useConfirm } from '../../components/ui/ConfirmDialog';

interface CredentialItem {
  id: string;
  name: string;
  key_prefix: string;
  allowed_source_systems: string[];
  allowed_project_ids: string[];
  max_authority_tier: string;
  status: string;
  created_by: string;
  created_at: string | null;
}

export function CredentialsPanel({
  token,
  projects = [],
}: {
  token: string | undefined;
  projects?: ProjectItem[];
}) {
  const [items, setItems] = useState<CredentialItem[]>([]);
  const confirm = useConfirm();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [sources, setSources] = useState('');
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError('');
    try {
      const res = await apiJson<{ items: CredentialItem[] }>(
        '/api/v1/governance/credentials',
        token
      );
      setItems(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取接入凭据失败（仅空间管理员可见）');
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !name.trim() || busy) return;
    setBusy(true);
    setError('');
    setCreatedKey(null);
    try {
      const res = await apiJson<{ api_key: string }>('/api/v1/governance/credentials', token, {
        method: 'POST',
        body: JSON.stringify({
          name: name.trim(),
          allowed_source_systems: sources.split(',').map((s) => s.trim()).filter(Boolean),
          allowed_project_ids: selectedProjectId ? [selectedProjectId] : [],
          max_authority_tier: 'reference',
        }),
      });
      setCreatedKey(res.api_key);
      setName('');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建凭据失败');
    } finally {
      setBusy(false);
    }
  };

  const handleRevoke = async (id: string) => {
    if (!token || busy) return;
    const ok = await confirm({
      title: '吊销接入凭据',
      description: '确认吊销该接入凭据吗？吊销后外部推送将立即失效。',
      confirmText: '确认吊销',
      tone: 'danger',
    });
    if (!ok) return;
    setBusy(true);
    setError('');
    try {
      await apiJson(`/api/v1/governance/credentials/${encodeURIComponent(id)}`, token, {
        method: 'DELETE',
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '吊销失败');
    } finally {
      setBusy(false);
    }
  };

  const copy = (id: string, text: string) => {
    void navigator.clipboard?.writeText(text);
    setCopiedKey(id);
    window.setTimeout(() => setCopiedKey((prev) => (prev === id ? null : prev)), 1500);
  };

  const sampleProjectId = selectedProjectId || projects[0]?.id || '<PROJECT_ID>';
  const sampleSource = sources.split(',')[0]?.trim() || '<SOURCE_SYSTEM>';
  const curlSample = `curl -X POST ${window.location.origin}/api/v1/ingest \\
  -H "Content-Type: application/json" \\
  -H "X-Ingest-Tenant: <YOUR_TENANT_ID>" \\
  -H "X-Ingest-Key: ${createdKey || '<YOUR_AK_KEY>'}" \\
  -d '{
    "source_system": "${sampleSource}",
    "external_id": "ticket-1001",
    "project_id": "${sampleProjectId}",
    "title": "示例工单标题",
    "content": "这里是已脱敏或待处理的正文内容",
    "ingest_mode": "raw"
  }'`;

  const projectNameMap = new Map(projects.map((p) => [p.id, p.name]));

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <KeyRound className="h-4 w-4 text-indigo-600" />
            外部推送接入凭据（M2M API Key）
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            数据库仅保存 SHA-256 哈希，明文 Key 仅在生成当次显示一次；调用推送接口需同时携带 <code className="rounded bg-slate-100 px-1">X-Ingest-Tenant</code> 与 <code className="rounded bg-slate-100 px-1">X-Ingest-Key</code>。
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw className="h-3 w-3" /> 刷新
        </button>
      </div>

      <form onSubmit={(e) => void handleCreate(e)} className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-4 space-y-3">
        <div className="text-xs font-semibold text-slate-800">创建接入凭据</div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <label className="grid gap-1 text-[11px] font-medium text-slate-600">
            凭据名称 *
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              placeholder="例如 工单自动同步"
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-normal text-slate-900"
            />
          </label>
          <label className="grid gap-1 text-[11px] font-medium text-slate-600">
            允许来源标识（逗号分隔，选填）
            <input
              value={sources}
              onChange={(e) => setSources(e.target.value)}
              placeholder="例如 ticket_sync（留空不限来源）"
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-normal text-slate-900"
            />
          </label>
          <label className="grid gap-1 text-[11px] font-medium text-slate-600">
            限定知识库（选填，留空不限）
            <select
              value={selectedProjectId}
              onChange={(e) => setSelectedProjectId(e.target.value)}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-normal text-slate-900"
            >
              <option value="">不限制知识库</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          </label>
        </div>
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={busy || !name.trim()}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" /> 生成接入凭据
          </button>
        </div>
      </form>

      {createdKey && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span className="font-mono break-all">新凭据（仅显示一次）：{createdKey}</span>
          <button
            type="button"
            onClick={() => copy('key', createdKey)}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-amber-300 bg-white px-2 text-[11px] hover:bg-amber-100"
          >
            {copiedKey === 'key' ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
            复制 Key
          </button>
        </div>
      )}

      {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>}

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-slate-100 text-slate-500">
              <th className="py-2 pr-3 font-medium">名称</th>
              <th className="py-2 px-3 font-medium">Key 前缀</th>
              <th className="py-2 px-3 font-medium">允许来源 / 知识库</th>
              <th className="py-2 px-3 font-medium">状态</th>
              <th className="py-2 pl-3 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody
            className={`divide-y divide-slate-100 transition-opacity duration-150 ${
              loading && items.length > 0 ? 'pointer-events-none opacity-60' : 'opacity-100'
            }`}
            aria-busy={loading}
          >
            {loading && items.length === 0 ? (
              <tr><td colSpan={5} className="py-6 text-center text-slate-400">正在加载凭据…</td></tr>
            ) : !loading && items.length === 0 ? (
              <tr><td colSpan={5} className="py-6 text-center text-slate-400">暂无接入凭据，可点击上方「生成接入凭据」创建</td></tr>
            ) : items.map((c) => (
              <tr key={c.id} className="hover:bg-slate-50/70">
                <td className="py-2.5 pr-3 font-medium text-slate-800">{c.name}</td>
                <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600">{c.key_prefix}…</td>
                <td className="py-2.5 px-3 text-[11px] text-slate-500">
                  {c.allowed_source_systems.join('、') || '不限来源'} ·{' '}
                  {c.allowed_project_ids.length
                    ? c.allowed_project_ids.map((id) => projectNameMap.get(id) || id).join('、')
                    : '不限知识库'}
                </td>
                <td className="py-2.5 px-3">
                  <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                    c.status === 'active' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-200 text-slate-600'
                  }`}>{c.status === 'active' ? '有效' : '已吊销'}</span>
                </td>
                <td className="py-2.5 pl-3 text-right">
                  {c.status === 'active' && (
                    <button type="button" disabled={busy} onClick={() => void handleRevoke(c.id)} className="inline-flex h-8 items-center gap-1 rounded-lg border border-rose-200 px-2.5 text-xs text-rose-600 hover:bg-rose-50 disabled:opacity-50">
                      <Trash2 className="h-3 w-3" /> 吊销
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="space-y-1.5 border-t border-slate-100 pt-3">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-slate-700">外部推送调用样例（curl）</span>
          <button
            type="button"
            onClick={() => copy('curl', curlSample)}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 text-[11px] text-slate-600 hover:bg-slate-50"
          >
            {copiedKey === 'curl' ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
            复制样例
          </button>
        </div>
        <pre className="overflow-x-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] leading-relaxed text-slate-100">
          {curlSample}
        </pre>
      </div>
    </section>
  );
}
