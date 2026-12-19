import { useEffect, useState } from 'react';
import { History, RefreshCw, Shield, UserMinus, UserPlus } from 'lucide-react';
import {
  apiJson,
  type AuditEventItem,
  type ProjectItem,
  type ProjectMember,
} from '../../api/client';

export function GovernancePage({ token }: { token: string | undefined }) {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [projectId, setProjectId] = useState('');
  const [projectMembers, setProjectMembers] = useState<{ projectId: string; members: ProjectMember[]; isAdmin: boolean }>();
  const [auditLogs, setAuditLogs] = useState<AuditEventItem[]>([]);
  const [auditError, setAuditError] = useState('');
  const [memberError, setMemberError] = useState('');
  const [projectError, setProjectError] = useState('');
  const [targetUser, setTargetUser] = useState('');
  const [relation, setRelation] = useState<'viewer' | 'editor' | 'admin'>('viewer');
  const [banner, setBanner] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [memberRefresh, setMemberRefresh] = useState(0);
  const [auditRefresh, setAuditRefresh] = useState(0);
  const currentMembers = projectMembers?.projectId === projectId ? projectMembers : undefined;
  const members = currentMembers?.members ?? [];
  const isAdmin = currentMembers?.isAdmin ?? false;

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/projects', token, { signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) return;
        setProjects(res.projects);
        setProjectId((current) => res.projects.some((project) => project.id === current) ? current : '');
        setProjectError('');
      })
      .catch(() => { if (!controller.signal.aborted) setProjectError('项目列表加载失败，请刷新重试。'); });
    return () => controller.abort();
  }, [token]);

  useEffect(() => {
    setProjectMembers(undefined);
    setMemberError('');
    if (!token || !projectId) return;
    const controller = new AbortController();
    void apiJson<{ is_admin: boolean; members: ProjectMember[] }>(
      `/api/v1/governance/projects/${encodeURIComponent(projectId)}/members`,
      token, { signal: controller.signal }
    ).then((res) => {
      if (!controller.signal.aborted) setProjectMembers({ projectId, members: res.members, isAdmin: res.is_admin });
    }).catch(() => { if (!controller.signal.aborted) setMemberError('成员权限读取失败，请刷新重试。'); });
    return () => controller.abort();
  }, [projectId, token, memberRefresh]);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    setAuditError('');
    void apiJson<{ items: AuditEventItem[] }>('/api/v1/governance/audit-logs?limit=20', token, { signal: controller.signal })
      .then((res) => { if (!controller.signal.aborted) setAuditLogs(res.items); })
      .catch(() => { if (!controller.signal.aborted) setAuditError('审计记录刷新失败。'); });
    return () => controller.abort();
  }, [token, auditRefresh]);

  const changeMember = async (action: 'grant' | 'revoke', uid: string, rel: ProjectMember['relation']) => {
    if (!projectId || !uid || !token || !isAdmin || busy) return;
    setBusy(true);
    setBanner(null);
    const path = `/api/v1/governance/projects/${encodeURIComponent(projectId)}/members`;
    try {
      const result = action === 'grant'
        ? await apiJson<{ status: string }>(path, token, {
            method: 'POST', body: JSON.stringify({ target_user_id: uid, relation: rel }),
          })
        : await apiJson<{ status: string }>(`${path}?target_user_id=${encodeURIComponent(uid)}&relation=${rel}`, token, {
            method: 'DELETE',
          });
      if (result.status !== (action === 'grant' ? 'granted' : 'revoked')) {
        setBanner('权限操作结果待确认，请查看成员列表。');
      } else {
        setBanner(action === 'grant' ? '授予请求已完成。' : '撤销请求已完成。');
        if (action === 'grant') setTargetUser('');
      }
    } catch {
      setBanner('未能确认权限操作结果，请查看刷新后的成员列表。');
    } finally {
      // 新旧项目的成员和管理员状态不可混用，操作后回查当前项目。
      setProjectMembers(undefined);
      setMemberRefresh((value) => value + 1);
      setAuditRefresh((value) => value + 1);
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-base font-semibold text-slate-900 flex items-center gap-2">
              <Shield className="h-4 w-4 text-indigo-600" />
              私密项目与成员权限治理（OpenFGA ReBAC）
            </h1>
            <p className="text-xs text-slate-500">
              项目默认私密；所有授/撤权直接写入固定版本 OpenFGA 模型并记录 PG17 不可篡改审计日志
            </p>
          </div>
          <select
            value={projectId}
            aria-label="选择要管理成员的知识库"
            disabled={busy}
            onChange={(e) => {
              setProjectId(e.target.value);
              setBanner(null);
              setMemberError('');
              setTargetUser('');
            }}
            className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">请选择知识库</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>

        {isAdmin && (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
            <input
              value={targetUser}
              onChange={(e) => setTargetUser(e.target.value)}
              placeholder="目标用户名（例如 bob）"
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
            />
            <select
              value={relation}
              onChange={(e) => setRelation(e.target.value as 'viewer' | 'editor' | 'admin')}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="viewer">viewer（只读问答与浏览）</option>
              <option value="editor">editor（读写沉淀）</option>
              <option value="admin">admin（项目管理员）</option>
            </select>
            <button
              type="button"
              disabled={busy || !targetUser.trim()}
              onClick={() => void changeMember('grant', targetUser.trim(), relation)}
              className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <UserPlus className="h-3.5 w-3.5" /> 授予权限
            </button>
          </div>
        )}

        {banner && (
          <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs text-indigo-800">
            {banner}
          </div>
        )}

        <div className="divide-y divide-slate-100 rounded-xl border border-slate-200">
          {projectError || memberError ? (
            <p role="alert" className="p-5 text-sm text-rose-700">{projectError || memberError}</p>
          ) : !projectId ? (
            <p className="p-5 text-sm text-slate-500">请选择要管理成员的知识库。</p>
          ) : !currentMembers ? (
            <p role="status" className="p-5 text-sm text-slate-500">正在读取成员权限…</p>
          ) : members.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-400">暂无成员记录</div>
          ) : (
            members.map((m) => (
              <div key={`${m.user_id}-${m.relation}`} className="flex items-center justify-between px-4 py-3 text-xs">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-slate-800">{m.user_id}</span>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-600">
                    {m.relation}
                  </span>
                </div>
                {isAdmin && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void changeMember('revoke', m.user_id, m.relation)}
                    className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2 py-1 text-[11px] text-rose-600 hover:bg-rose-50"
                  >
                    <UserMinus className="h-3 w-3" /> 撤权
                  </button>
                )}
              </div>
            ))
          )}
        </div>
      </section>

      {/* PG17 不可篡改审计流水 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-1.5">
              <History className="h-4 w-4 text-indigo-600" />
              实时不可篡改审计流水（PG17 audit.audit_events）
            </h2>
            <p className="text-xs text-slate-500">
              运行角色仅具备 INSERT/SELECT 权限，禁止 UPDATE/DELETE 篡改历史记录
            </p>
          </div>
          <button
            type="button"
            onClick={() => setAuditRefresh((value) => value + 1)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw className="h-3 w-3" /> 刷新
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-100 text-slate-500">
                <th className="py-2 pr-3 font-medium">动作</th>
                <th className="py-2 px-3 font-medium">操作主体</th>
                <th className="py-2 px-3 font-medium">目标资源</th>
                <th className="py-2 pl-3 text-right font-medium">时间</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {auditError ? (
                <tr><td colSpan={4} className="p-3 text-rose-700" role="alert">{auditError}</td></tr>
              ) : auditLogs.length === 0 ? (
                <tr>
                  <td colSpan={4} className="py-6 text-center text-slate-400">
                    暂无审计流水
                  </td>
                </tr>
              ) : (
                auditLogs.map((ev) => (
                  <tr key={ev.id} className="hover:bg-slate-50/70">
                    <td className="py-2 pr-3">
                      <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-700">
                        {ev.action}
                      </span>
                    </td>
                    <td className="py-2 px-3 font-mono text-slate-600">{ev.actor_id}</td>
                    <td className="py-2 px-3 font-mono text-slate-500">
                      {ev.resource_type}:{ev.resource_id}
                    </td>
                    <td className="py-2 pl-3 text-right font-mono text-[11px] text-slate-400">
                      {ev.created_at ? ev.created_at.replace('T', ' ').slice(0, 19) : '—'}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
