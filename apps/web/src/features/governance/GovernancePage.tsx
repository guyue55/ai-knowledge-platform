import { useEffect, useState } from 'react';
import { Shield, UserMinus, UserPlus } from 'lucide-react';
import { apiJson, type ProjectItem, type ProjectMember } from '../../api/client';

export function GovernancePage({ token }: { token: string | undefined }) {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [projectId, setProjectId] = useState('');
  const [members, setMembers] = useState<ProjectMember[]>([]);
  const [isAdmin, setIsAdmin] = useState(false);
  const [targetUser, setTargetUser] = useState('');
  const [relation, setRelation] = useState<'viewer' | 'editor' | 'admin'>('viewer');
  const [banner, setBanner] = useState<string | null>(null);

  const loadMembers = async (pid: string) => {
    if (!token || !pid) return;
    const res = await apiJson<{ is_admin: boolean; members: ProjectMember[] }>(
      `/api/v1/governance/projects/${pid}/members`,
      token
    );
    setIsAdmin(res.is_admin);
    setMembers(res.members);
  };

  useEffect(() => {
    if (!token) return;
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/projects', token).then((res) => {
      setProjects(res.projects);
      if (res.projects.length > 0) {
        setProjectId(res.projects[0].id);
        void loadMembers(res.projects[0].id);
      }
    });
  }, [token]);

  const handleGrant = async () => {
    if (!projectId || !targetUser.trim()) return;
    setBanner(null);
    try {
      await apiJson(`/api/v1/governance/projects/${projectId}/members`, token, {
        method: 'POST',
        body: JSON.stringify({ target_user_id: targetUser.trim(), relation }),
      });
      setBanner(`已授予 ${targetUser.trim()} 在该项目上的 ${relation} 权限（实时生效并落审计日志）`);
      setTargetUser('');
      await loadMembers(projectId);
    } catch (err) {
      setBanner(`授权失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleRevoke = async (uid: string, rel: ProjectMember['relation']) => {
    setBanner(null);
    try {
      await apiJson(
        `/api/v1/governance/projects/${projectId}/members?target_user_id=${encodeURIComponent(uid)}&relation=${rel}`,
        token,
        { method: 'DELETE' }
      );
      setBanner(`已即时撤销 ${uid} 的 ${rel} 权限（刷新与重问立即可见拦截）`);
      await loadMembers(projectId);
    } catch (err) {
      setBanner(`撤权失败：${err instanceof Error ? err.message : String(err)}`);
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
            onChange={(e) => {
              setProjectId(e.target.value);
              void loadMembers(e.target.value);
            }}
            className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.id})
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
              disabled={!targetUser.trim()}
              onClick={() => void handleGrant()}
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
          {members.length === 0 ? (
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
                    onClick={() => void handleRevoke(m.user_id, m.relation)}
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
    </div>
  );
}
