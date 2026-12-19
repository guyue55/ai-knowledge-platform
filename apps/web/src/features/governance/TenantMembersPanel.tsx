import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Trash2, UserPlus, Users } from 'lucide-react';
import { apiJson } from '../../api/client';

export interface TenantMemberItem {
  user_id: string;
  display_name: string;
  email: string;
  role: 'admin' | 'member';
  status: 'active' | 'disabled';
  updated_at: string | null;
}

export function TenantMembersPanel({
  token,
  onLoaded,
}: {
  token: string | undefined;
  onLoaded?: (items: TenantMemberItem[]) => void;
}) {
  const [items, setItems] = useState<TenantMemberItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [newUid, setNewUid] = useState('');
  const [newName, setNewName] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newRole, setNewRole] = useState<'member' | 'admin'>('member');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError('');
    try {
      const res = await apiJson<{ items: TenantMemberItem[] }>(
        '/api/v1/governance/tenant-members',
        token
      );
      setItems(res.items);
      onLoaded?.(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取空间成员失败（仅空间管理员可见）');
    } finally {
      setLoading(false);
    }
  }, [token, onLoaded]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !newUid.trim() || busy) return;
    setBusy(true);
    setNotice('');
    setError('');
    try {
      await apiJson('/api/v1/governance/tenant-members', token, {
        method: 'POST',
        body: JSON.stringify({
          user_id: newUid.trim(),
          display_name: newName.trim(),
          email: newEmail.trim(),
          role: newRole,
        }),
      });
      setNewUid('');
      setNewName('');
      setNewEmail('');
      setNotice('已登记成员并同步空间角色。');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '添加成员失败');
    } finally {
      setBusy(false);
    }
  };

  const handlePatch = async (uid: string, patch: Partial<Pick<TenantMemberItem, 'role' | 'status'>>) => {
    if (!token || busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await apiJson(`/api/v1/governance/tenant-members/${encodeURIComponent(uid)}`, token, {
        method: 'PATCH',
        body: JSON.stringify(patch),
      });
      setNotice(`已更新成员「${uid}」。`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新成员失败');
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async (uid: string) => {
    if (!token || busy || !window.confirm(`确认将成员「${uid}」移出当前空间并撤销其空间角色吗？`)) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await apiJson(`/api/v1/governance/tenant-members/${encodeURIComponent(uid)}`, token, {
        method: 'DELETE',
      });
      setNotice(`已移出成员「${uid}」。`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '移出成员失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <Users className="h-4 w-4 text-indigo-600" />
            空间成员管理
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            登录账号与密码由统一认证（Keycloak）托管；在此登记已有账号后，即可在「知识库授权」中下拉选人赋权。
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

      <form onSubmit={(e) => void handleAdd(e)} className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-4 space-y-3">
        <div className="text-xs font-semibold text-slate-800">添加 / 登记空间成员</div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          <label className="grid gap-1 text-[11px] font-medium text-slate-600">
            登录账号 ID *
            <input
              value={newUid}
              onChange={(e) => setNewUid(e.target.value)}
              placeholder="例如 bob"
              required
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-normal text-slate-900"
            />
          </label>
          <label className="grid gap-1 text-[11px] font-medium text-slate-600">
            显示名称（选填）
            <input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="例如 张三"
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-normal text-slate-900"
            />
          </label>
          <label className="grid gap-1 text-[11px] font-medium text-slate-600">
            邮箱（选填）
            <input
              value={newEmail}
              onChange={(e) => setNewEmail(e.target.value)}
              placeholder="例如 bob@company.com"
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-normal text-slate-900"
            />
          </label>
          <label className="grid gap-1 text-[11px] font-medium text-slate-600">
            空间角色
            <select
              value={newRole}
              onChange={(e) => setNewRole(e.target.value as 'member' | 'admin')}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-normal text-slate-900"
            >
              <option value="member">空间成员</option>
              <option value="admin">空间管理员</option>
            </select>
          </label>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-[11px] text-slate-500">
            提示：如需创建可登录的新账号密码，请先在 Keycloak 控制台建号，再在此登记。
          </span>
          <button
            type="submit"
            disabled={busy || !newUid.trim()}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <UserPlus className="h-3.5 w-3.5" /> 添加成员
          </button>
        </div>
      </form>

      {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>}
      {notice && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{notice}</div>}

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-slate-100 text-slate-500">
              <th className="py-2 pr-3 font-medium">登录账号</th>
              <th className="py-2 px-3 font-medium">显示名 / 邮箱</th>
              <th className="py-2 px-3 font-medium">空间角色</th>
              <th className="py-2 px-3 font-medium">状态</th>
              <th className="py-2 pl-3 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={5} className="py-6 text-center text-slate-400">正在加载成员…</td></tr>
            ) : items.length === 0 ? (
              <tr><td colSpan={5} className="py-6 text-center text-slate-400">暂无成员记录</td></tr>
            ) : items.map((m) => (
              <tr key={m.user_id} className="hover:bg-slate-50/70">
                <td className="py-2.5 pr-3 font-mono font-medium text-slate-800">{m.user_id}</td>
                <td className="py-2.5 px-3 text-slate-600">{m.display_name}{m.email ? ` · ${m.email}` : ''}</td>
                <td className="py-2.5 px-3">
                  <select
                    aria-label={`${m.user_id} 空间角色`}
                    value={m.role}
                    disabled={busy}
                    onChange={(e) => void handlePatch(m.user_id, { role: e.target.value as 'admin' | 'member' })}
                    className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
                  >
                    <option value="member">空间成员</option>
                    <option value="admin">空间管理员</option>
                  </select>
                </td>
                <td className="py-2.5 px-3">
                  <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                    m.status === 'active' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-200 text-slate-600'
                  }`}>
                    {m.status === 'active' ? '正常' : '已禁用'}
                  </span>
                </td>
                <td className="py-2.5 pl-3 text-right">
                  <div className="inline-flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handlePatch(m.user_id, { status: m.status === 'active' ? 'disabled' : 'active' })}
                      className="h-8 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                    >
                      {m.status === 'active' ? '禁用' : '启用'}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleRemove(m.user_id)}
                      className="inline-flex h-8 items-center gap-1 rounded-lg border border-rose-200 px-2.5 text-xs text-rose-600 hover:bg-rose-50 disabled:opacity-50"
                    >
                      <Trash2 className="h-3 w-3" /> 移出
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
