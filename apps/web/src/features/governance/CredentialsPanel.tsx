import { useCallback, useEffect, useState } from 'react';
import { Copy, KeyRound, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { apiJson } from '../../api/client';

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

export function CredentialsPanel({ token }: { token: string | undefined }) {
  const [items, setItems] = useState<CredentialItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [sources, setSources] = useState('');
  const [projects, setProjects] = useState('');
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
          allowed_project_ids: projects.split(',').map((s) => s.trim()).filter(Boolean),
          max_authority_tier: 'reference',
        }),
      });
      setCreatedKey(res.api_key);
      setName('');
      setSources('');
      setProjects('');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建凭据失败');
    } finally {
      setBusy(false);
    }
  };

  const handleRevoke = async (id: string) => {
    if (!token || busy || !window.confirm('确认吊销该接入凭据吗？吊销后外部推送将立即失效。')) return;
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

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <KeyRound className="h-4 w-4 text-indigo-600" />
            外部推送接入凭据（M2M API Key）
          </h2>
          <p className="text-xs text-slate-500">
            数据库仅保存 SHA-256 哈希；调用推送接口时需同时携带 <code className="rounded bg-slate-100 px-1">X-Ingest-Tenant</code> 与 <code className="rounded bg-slate-100 px-1">X-Ingest-Key</code> 请求头
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw className="h-3 w-3" /> 刷新
        </button>
      </div>

      <form onSubmit={(e) => void handleCreate(e)} className="grid grid-cols-1 gap-2 rounded-xl bg-slate-50 p-3 md:grid-cols-[1fr_1fr_1fr_auto]">
        <input value={name} onChange={(e) => setName(e.target.value)} required placeholder="凭据名称，如 工单同步" className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs" />
        <input value={sources} onChange={(e) => setSources(e.target.value)} placeholder="允许来源（逗号分隔，选填）" className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs" />
        <input value={projects} onChange={(e) => setProjects(e.target.value)} placeholder="允许知识库 ID（逗号分隔，选填）" className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs" />
        <button type="submit" disabled={busy || !name.trim()} className="inline-flex items-center justify-center gap-1 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50">
          <Plus className="h-3.5 w-3.5" /> 生成 Key
        </button>
      </form>

      {createdKey && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span className="font-mono break-all">新凭据（仅显示一次）：{createdKey}</span>
          <button
            type="button"
            onClick={() => void navigator.clipboard?.writeText(createdKey)}
            className="inline-flex items-center gap-1 rounded-md border border-amber-300 bg-white px-2 py-1 text-[11px] hover:bg-amber-100"
          >
            <Copy className="h-3 w-3" /> 复制
          </button>
        </div>
      )}

      {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>}

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-slate-100 text-slate-500">
              <th className="py-2 pr-3 font-medium">名称</th>
              <th className="py-2 px-3 font-medium">前缀</th>
              <th className="py-2 px-3 font-medium">允许来源 / 库</th>
              <th className="py-2 px-3 font-medium">状态</th>
              <th className="py-2 pl-3 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={5} className="py-6 text-center text-slate-400">正在加载凭据…</td></tr>
            ) : items.length === 0 ? (
              <tr><td colSpan={5} className="py-6 text-center text-slate-400">暂无接入凭据</td></tr>
            ) : items.map((c) => (
              <tr key={c.id}>
                <td className="py-2 pr-3 font-medium text-slate-800">{c.name}</td>
                <td className="py-2 px-3 font-mono text-[11px] text-slate-600">{c.key_prefix}…</td>
                <td className="py-2 px-3 text-[11px] text-slate-500">
                  {[c.allowed_source_systems.join(',') || '不限来源', c.allowed_project_ids.join(',') || '不限库'].join(' · ')}
                </td>
                <td className="py-2 px-3">
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    c.status === 'active' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-200 text-slate-600'
                  }`}>{c.status === 'active' ? '有效' : '已吊销'}</span>
                </td>
                <td className="py-2 pl-3 text-right">
                  {c.status === 'active' && (
                    <button type="button" disabled={busy} onClick={() => void handleRevoke(c.id)} className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2 py-1 text-[11px] text-rose-600 hover:bg-rose-50">
                      <Trash2 className="h-3 w-3" /> 吊销
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
