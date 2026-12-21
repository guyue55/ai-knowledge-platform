import { useEffect, useState } from 'react';
import { History, KeyRound, Plug, RefreshCw, Shield, UserMinus, UserPlus, Users } from 'lucide-react';
import {
  apiJson,
  type AuditEventItem,
  type ProjectItem,
  type ProjectMember,
} from '../../api/client';
import { PageHeader, PanelCard } from '../../components/ui/Primitives';
import { CredentialsPanel } from './CredentialsPanel';
import { McpPanel } from './McpPanel';
import { TenantMembersPanel, type TenantMemberItem } from './TenantMembersPanel';

const AUDIT_ACTION_LABELS: Record<string, string> = {
  'governance:grant': '授予知识库权限',
  'governance:revoke': '撤销知识库权限',
  'member:add': '添加空间成员',
  'member:update': '更新成员信息',
  'member:remove': '移出空间成员',
  'member:reset_password': '重置成员密码',
  'credential:create': '创建接入凭据',
  'credential:revoke': '吊销接入凭据',
  'project:creation_requested': '申请创建知识库',
  'project:create': '创建知识库',
  'project:rename': '修改知识库设置',
  'project:delete': '删除知识库',
  'folder:create': '创建目录',
  'folder:rename': '重命名目录',
  'folder:delete': '删除目录',
  'document:move': '移动文档',
  'document:delete': '删除文档',
  'workspace:delete': '删除文档',
  'workspace:export_skill': '导出知识 Skill 包',
  'ingest:indexed': '文档入库完成',
  'ingest:discarded': '跳过无关内容',
  'ingest:failed': '文档入库失败',
  'ingest:worker_failed': '异步入库失败',
  'ingest:update_acl': '更新文档权限',
  'ingest:delete': '外部推送删除文档',
  'model:config_update': '更新模型配置',
  'model:reindex': '重建向量索引',
  'review:approve': '审核通过',
  'review:reject': '审核驳回',
};

const RESOURCE_TYPE_LABELS: Record<string, string> = {
  project: '知识库',
  folder: '目录',
  document: '文档',
  tenant_member: '空间成员',
  ingest_credential: '接入凭据',
  ingest_job: '入库任务',
  model_config: '模型配置',
  embedding_index: '向量索引',
};

const RELATION_LABELS: Record<string, string> = {
  viewer: '只读',
  editor: '可编辑',
  admin: '管理员',
  member: '空间成员',
};

function formatAuditDetail(ev: AuditEventItem, projectMap: Map<string, string>): string {
  const detail = (ev.detail || {}) as Record<string, unknown>;
  const typeLabel = RESOURCE_TYPE_LABELS[ev.resource_type] || ev.resource_type;
  if (ev.resource_type === 'project') {
    const name = String(detail.to || detail.name || projectMap.get(ev.resource_id) || '').trim();
    if (name) return `${typeLabel}「${name}」`;
  }
  if (ev.action === 'governance:grant' || ev.action === 'governance:revoke') {
    const uid = String(detail.target_user_id || '').trim();
    const rel = RELATION_LABELS[String(detail.relation || '')] || String(detail.relation || '');
    const proj = projectMap.get(ev.resource_id) || '';
    if (uid) return `${proj ? `知识库「${proj}」 · ` : ''}${uid}（${rel}）`;
  }
  if (ev.resource_type === 'tenant_member') {
    const rel = RELATION_LABELS[String(detail.role || '')] || '';
    const status = detail.status === 'disabled' ? '已禁用' : detail.status === 'active' ? '正常' : '';
    return `${typeLabel}「${ev.resource_id}」${[rel, status].filter(Boolean).length ? `（${[rel, status].filter(Boolean).join(' · ')}）` : ''}`;
  }
  if (ev.resource_type === 'ingest_credential') {
    const name = String(detail.name || '').trim();
    return name ? `${typeLabel}「${name}」` : `${typeLabel}（${ev.resource_id}）`;
  }
  if (detail.name) return `${typeLabel}「${String(detail.name)}」`;
  if (detail.model_name) return `${typeLabel}「${String(detail.model_name)}」`;
  return `${typeLabel}（${ev.resource_id.length > 18 ? `${ev.resource_id.slice(0, 14)}…` : ev.resource_id}）`;
}

export function GovernancePage({ token }: { token: string | undefined }) {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [projectId, setProjectId] = useState('');
  const [projectMembers, setProjectMembers] = useState<{ projectId: string; members: ProjectMember[]; isAdmin: boolean }>();
  const [auditLogs, setAuditLogs] = useState<AuditEventItem[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState('');
  const [govTab, setGovTab] = useState<'members' | 'tenant' | 'credentials' | 'mcp' | 'audit'>('members');
  const [directoryMembers, setDirectoryMembers] = useState<TenantMemberItem[]>([]);
  const [auditAction, setAuditAction] = useState('');
  const [auditQuery, setAuditQuery] = useState('');
  const [auditLimit, setAuditLimit] = useState(20);
  const [auditOffset, setAuditOffset] = useState(0);
  const [auditTotal, setAuditTotal] = useState(0);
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
    if (!token) {
      setDirectoryMembers([]);
      return;
    }
    const controller = new AbortController();
    void apiJson<{ items: TenantMemberItem[] }>('/api/v1/governance/tenant-members', token, {
      signal: controller.signal,
    })
      .then((res) => { if (!controller.signal.aborted) setDirectoryMembers(res.items); })
      .catch(() => { /* 非空间管理员无权读取目录，保留手动输入 */ });
    return () => controller.abort();
  }, [token]);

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
    if (!token || govTab !== 'audit') return;
    const controller = new AbortController();
    setAuditLoading(true);
    const timer = window.setTimeout(() => {
      setAuditError('');
      const params = new URLSearchParams({ limit: String(auditLimit), offset: String(auditOffset) });
      if (auditAction) params.set('action', auditAction);
      if (auditQuery.trim()) params.set('q', auditQuery.trim());
      void apiJson<{ items: AuditEventItem[]; total?: number }>(
        `/api/v1/governance/audit-logs?${params.toString()}`,
        token,
        { signal: controller.signal }
      )
        .then((res) => {
          if (!controller.signal.aborted) {
            setAuditLogs(res.items);
            setAuditTotal(typeof res.total === 'number' ? res.total : res.items.length);
          }
        })
        .catch(() => { if (!controller.signal.aborted) setAuditError('审计记录刷新失败。'); })
        .finally(() => { if (!controller.signal.aborted) setAuditLoading(false); });
    }, 180);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [token, govTab, auditRefresh, auditLimit, auditOffset, auditAction, auditQuery]);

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
      <div className="inline-flex flex-wrap rounded-xl border border-slate-200 bg-white p-1 shadow-xs">
        <button
          type="button"
          onClick={() => setGovTab('members')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
            govTab === 'members' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <Shield className="h-3.5 w-3.5" />
          知识库授权
        </button>
        <button
          type="button"
          onClick={() => setGovTab('tenant')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
            govTab === 'tenant' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <Users className="h-3.5 w-3.5" />
          空间成员
        </button>
        <button
          type="button"
          onClick={() => setGovTab('credentials')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
            govTab === 'credentials' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <KeyRound className="h-3.5 w-3.5" />
          接入凭据
        </button>
        <button
          type="button"
          onClick={() => setGovTab('mcp')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
            govTab === 'mcp' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <Plug className="h-3.5 w-3.5" />
          MCP 接入
        </button>
        <button
          type="button"
          onClick={() => setGovTab('audit')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
            govTab === 'audit' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <History className="h-3.5 w-3.5" />
          操作审计日志
        </button>
      </div>

      {govTab === 'tenant' && <TenantMembersPanel token={token} onLoaded={setDirectoryMembers} />}
      {govTab === 'credentials' && <CredentialsPanel token={token} projects={projects} />}
      {govTab === 'mcp' && <McpPanel />}

      {govTab === 'members' && (
      <PanelCard className="p-5 space-y-4">
        <PageHeader
          title="知识库与成员权限管理"
          subtitle="新建知识库默认私密；所有成员授/撤权即时生效并记录操作审计日志"
          icon={<Shield className="h-4 w-4 text-indigo-600" />}
          actions={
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
              className="h-8 rounded-lg border border-slate-300 bg-white px-3 text-xs"
            >
            <option value="">请选择知识库</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
            </select>
          }
        />

        {isAdmin && (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
            <input
              value={targetUser}
              onChange={(e) => setTargetUser(e.target.value)}
              placeholder="目标用户名（例如 bob）"
              list="tenant-members-datalist"
              className="h-8 w-52 rounded-lg border border-slate-300 bg-white px-3 text-xs"
            />
            <datalist id="tenant-members-datalist">
              {directoryMembers.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.display_name}
                </option>
              ))}
            </datalist>
            <select
              value={relation}
              onChange={(e) => setRelation(e.target.value as 'viewer' | 'editor' | 'admin')}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs"
            >
              <option value="viewer">只读（浏览与问答）</option>
              <option value="editor">可编辑（写入与修改）</option>
              <option value="admin">管理员（管理成员）</option>
            </select>
            <button
              type="button"
              disabled={busy || !targetUser.trim()}
              onClick={() => void changeMember('grant', targetUser.trim(), relation)}
              className="inline-flex h-8 items-center gap-1 rounded-lg bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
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
            Object.entries(
              members.reduce<Record<string, ('viewer' | 'editor' | 'admin')[]>>((acc, m) => {
                const list = (acc[m.user_id] ||= []);
                if (!list.includes(m.relation)) list.push(m.relation);
                return acc;
              }, {}),
            )
              .map(([userId, relations]) => [
                userId,
                relations.sort(
                  (a, b) => ['admin', 'editor', 'viewer'].indexOf(a) - ['admin', 'editor', 'viewer'].indexOf(b),
                ),
              ] as const)
              .map(([userId, relations]) => (
              <div key={userId} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-slate-800">{userId}</span>
                  {relations.map((rel) => (
                    <span
                      key={rel}
                      className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600"
                    >
                      {RELATION_LABELS[rel] || rel}
                    </span>
                  ))}
                </div>
                {isAdmin && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {relations.map((rel) => (
                      <button
                        key={rel}
                        type="button"
                        disabled={busy}
                        onClick={() => void changeMember('revoke', userId, rel)}
                        className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2 py-1 text-[11px] text-rose-600 hover:bg-rose-50 disabled:opacity-50"
                      >
                        <UserMinus className="h-3 w-3" /> 撤{RELATION_LABELS[rel] || rel}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      </PanelCard>
      )}

      {/* 操作审计日志 */}
      {govTab === 'audit' && (
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-1.5">
              <History className="h-4 w-4 text-indigo-600" />
              操作审计日志
            </h2>
            <p className="text-xs text-slate-500">
              运行角色仅具备 INSERT/SELECT 权限，禁止 UPDATE/DELETE 篡改历史记录
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="筛选操作类型"
              value={auditAction}
              onChange={(e) => { setAuditAction(e.target.value); setAuditOffset(0); }}
              className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
            >
              <option value="">全部操作</option>
              <option value="governance:">知识库授权</option>
              <option value="member:">空间成员变更</option>
              <option value="credential:">接入凭据变更</option>
              <option value="project:">知识库变更</option>
              <option value="document:">文档变更</option>
              <option value="folder:">目录变更</option>
              <option value="model:">模型配置</option>
            </select>
            <input
              value={auditQuery}
              onChange={(e) => { setAuditQuery(e.target.value); setAuditOffset(0); }}
              placeholder="搜索操作人/对象…"
              className="h-8 w-40 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-700"
            />
            <select
              aria-label="显示条数"
              value={auditLimit}
              onChange={(e) => { setAuditLimit(Number(e.target.value)); setAuditOffset(0); }}
              className="h-8 rounded-lg border border-slate-200 bg-white px-2 text-xs text-slate-700"
            >
              <option value={20}>20 条</option>
              <option value={50}>50 条</option>
              <option value={100}>100 条</option>
            </select>
            <button
              type="button"
              onClick={() => setAuditRefresh((value) => value + 1)}
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-600 hover:bg-slate-50"
            >
              <RefreshCw className="h-3 w-3" /> 刷新
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-100 text-slate-500">
                <th className="py-2 pr-3 font-medium">操作内容</th>
                <th className="py-2 px-3 font-medium">操作人</th>
                <th className="py-2 px-3 font-medium">影响对象</th>
                <th className="py-2 pl-3 text-right font-medium">时间</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {auditError ? (
                <tr><td colSpan={4} className="p-3 text-rose-700" role="alert">{auditError}</td></tr>
              ) : auditLoading ? (
                <tr>
                  <td colSpan={4} className="py-6 text-center text-slate-400">
                    正在加载操作记录…
                  </td>
                </tr>
              ) : auditLogs.length === 0 ? (
                <tr>
                  <td colSpan={4} className="py-6 text-center text-slate-400">
                    暂无操作记录
                  </td>
                </tr>
              ) : (
                (() => {
                  const projectMap = new Map(projects.map((p) => [p.id, p.name]));
                  return auditLogs.map((ev) => (
                    <tr key={ev.id} className="hover:bg-slate-50/70">
                      <td className="py-2.5 pr-3">
                        <span
                          title={ev.action}
                          className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700"
                        >
                          {AUDIT_ACTION_LABELS[ev.action] || ev.action}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 font-medium text-slate-700">
                        {ev.actor_id.replace(/^user:/, '')}
                      </td>
                      <td className="py-2.5 px-3 text-slate-600" title={`${ev.resource_type}:${ev.resource_id}`}>
                        {formatAuditDetail(ev, projectMap)}
                      </td>
                      <td className="py-2.5 pl-3 text-right font-mono text-[11px] text-slate-400">
                        {ev.created_at ? ev.created_at.replace('T', ' ').slice(0, 19) : '—'}
                      </td>
                    </tr>
                  ));
                })()
              )}
            </tbody>
          </table>
        </div>
        {auditTotal > auditLimit && (
          <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-500">
            <span>
              第 {Math.floor(auditOffset / auditLimit) + 1} / {Math.max(1, Math.ceil(auditTotal / auditLimit))} 页 · 共 {auditTotal} 条
            </span>
            <div className="inline-flex items-center gap-1.5">
              <button
                type="button"
                disabled={auditOffset === 0}
                onClick={() => setAuditOffset(Math.max(0, auditOffset - auditLimit))}
                className="rounded-lg border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
              >
                上一页
              </button>
              <button
                type="button"
                disabled={auditOffset + auditLimit >= auditTotal}
                onClick={() => setAuditOffset(auditOffset + auditLimit)}
                className="rounded-lg border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </div>
        )}
      </section>
      )}
    </div>
  );
}
