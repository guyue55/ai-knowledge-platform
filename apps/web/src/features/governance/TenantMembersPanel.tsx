import { useCallback, useEffect, useState } from 'react';
import { KeyRound, RefreshCw, Trash2, UserPlus, Users, X } from 'lucide-react';
import { apiJson } from '../../api/client';
import { useConfirm } from '../../components/ui/ConfirmDialog';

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
  const confirm = useConfirm();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [newUid, setNewUid] = useState('');
  const [newName, setNewName] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newRole, setNewRole] = useState<'member' | 'admin'>('member');
  const [createAccount, setCreateAccount] = useState(false);
  const [initialPassword, setInitialPassword] = useState('');
  const [temporaryPassword, setTemporaryPassword] = useState(true);
  const [accountMgmtEnabled, setAccountMgmtEnabled] = useState(false);
  const [resetUserId, setResetUserId] = useState<string | null>(null);
  const [resetPasswordVal, setResetPasswordVal] = useState('');
  const [resetTemp, setResetTemp] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!resetUserId) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) {
        setResetUserId(null);
        setResetPasswordVal('');
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [resetUserId, busy]);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError('');
    try {
      const res = await apiJson<{ account_management_enabled?: boolean; items: TenantMemberItem[] }>(
        '/api/v1/governance/tenant-members',
        token
      );
      setAccountMgmtEnabled(Boolean(res.account_management_enabled));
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
      const res = await apiJson<{ account_created?: boolean }>('/api/v1/governance/tenant-members', token, {
        method: 'POST',
        body: JSON.stringify({
          user_id: newUid.trim(),
          display_name: newName.trim(),
          email: newEmail.trim(),
          role: newRole,
          create_login_account: createAccount,
          initial_password: createAccount ? initialPassword.trim() : null,
          temporary_password: temporaryPassword,
        }),
      });
      setNewUid('');
      setNewName('');
      setNewEmail('');
      setInitialPassword('');
      setNotice(
        res.account_created
          ? '已创建登录账号、登记成员并同步空间角色。'
          : '已登记成员并同步空间角色。',
      );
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

  const handleResetPassword = async () => {
    if (!token || !resetUserId || resetPasswordVal.length < 8 || busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await apiJson(`/api/v1/governance/tenant-members/${encodeURIComponent(resetUserId)}/reset-password`, token, {
        method: 'POST',
        body: JSON.stringify({ new_password: resetPasswordVal, temporary: resetTemp }),
      });
      setNotice(`已重置成员「${resetUserId}」的登录密码。`);
      setResetUserId(null);
      setResetPasswordVal('');
    } catch (err) {
      setError(err instanceof Error ? err.message : '重置密码失败');
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async (uid: string) => {
    if (!token || busy) return;
    const ok = await confirm({
      title: '移出空间成员',
      description: `确认将成员「${uid}」移出当前空间并级联撤销其全部知识库权限吗？`,
      confirmText: '确认移出',
      tone: 'danger',
    });
    if (!ok) return;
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
        {accountMgmtEnabled && (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200/70 bg-white px-3 py-2 text-xs">
            <label className="inline-flex cursor-pointer items-center gap-1.5 font-medium text-slate-700">
              <input
                type="checkbox"
                checked={createAccount}
                onChange={(e) => setCreateAccount(e.target.checked)}
                className="rounded border-slate-300"
              />
              同时创建可登录账号
            </label>
            {createAccount && (
              <>
                <input
                  type="password"
                  value={initialPassword}
                  onChange={(e) => setInitialPassword(e.target.value)}
                  placeholder="初始密码（至少 8 位）"
                  minLength={8}
                  required
                  className="h-8 w-48 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-900"
                />
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
                  <input
                    type="checkbox"
                    checked={temporaryPassword}
                    onChange={(e) => setTemporaryPassword(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  首次登录强制改密
                </label>
              </>
            )}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-[11px] text-slate-500">
            {accountMgmtEnabled
              ? '已接入认证服务账号管理：可直接创建账号（自动绑定当前空间）、重置密码及同步启停登录。'
              : '提示：后端未配置 KEYCLOAK_ADMIN_PASSWORD，如需新建可登录账号请先在 Keycloak 控制台建号，再在此登记。'}
          </span>
          <button
            type="submit"
            disabled={busy || !newUid.trim() || (createAccount && initialPassword.length < 8)}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <UserPlus className="h-3.5 w-3.5" /> {createAccount ? '创建并添加' : '添加成员'}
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
          <tbody
            className={`divide-y divide-slate-100 transition-opacity duration-150 ${
              loading && items.length > 0 ? 'pointer-events-none opacity-60' : 'opacity-100'
            }`}
            aria-busy={loading}
          >
            {loading && items.length === 0 ? (
              <tr><td colSpan={5} className="py-6 text-center text-slate-400">正在加载成员…</td></tr>
            ) : !loading && items.length === 0 ? (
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
                    {accountMgmtEnabled && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setResetUserId(m.user_id);
                          setResetPasswordVal('');
                          setResetTemp(true);
                        }}
                        className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                      >
                        <KeyRound className="h-3 w-3" /> 重置密码
                      </button>
                    )}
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

      {resetUserId && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
          onClick={() => {
            if (!busy) {
              setResetUserId(null);
              setResetPasswordVal('');
            }
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="reset-pwd-title"
            className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-5 shadow-xl space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 id="reset-pwd-title" className="text-sm font-semibold text-slate-900">
                  重置登录密码
                </h3>
                <p className="mt-0.5 text-xs text-slate-500">账号：{resetUserId}</p>
              </div>
              <button
                type="button"
                aria-label="关闭重置密码弹窗"
                disabled={busy}
                onClick={() => {
                  setResetUserId(null);
                  setResetPasswordVal('');
                }}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <label className="grid gap-1.5 text-xs font-medium text-slate-700">
              新密码（至少 8 位）
              <input
                type="password"
                value={resetPasswordVal}
                disabled={busy}
                onChange={(e) => setResetPasswordVal(e.target.value)}
                placeholder="请输入新密码"
                className="h-9 rounded-lg border border-slate-300 px-3 text-xs font-normal text-slate-900"
              />
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={resetTemp}
                disabled={busy}
                onChange={(e) => setResetTemp(e.target.checked)}
                className="rounded border-slate-300"
              />
              要求首次登录修改密码
            </label>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setResetUserId(null);
                  setResetPasswordVal('');
                }}
                className="h-8 rounded-lg border border-slate-200 px-3 text-xs text-slate-600 hover:bg-slate-50"
              >
                取消
              </button>
              <button
                type="button"
                disabled={busy || resetPasswordVal.length < 8}
                onClick={() => void handleResetPassword()}
                className="h-8 rounded-lg bg-slate-900 px-3.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {busy ? '提交中…' : '确认重置'}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
