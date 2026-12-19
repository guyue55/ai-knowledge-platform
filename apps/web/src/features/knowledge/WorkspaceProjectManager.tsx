import { useState } from 'react';
import {
  Check,
  FolderLock,
  FolderOpen,
  Pencil,
  Plus,
  RotateCcw,
  Trash2,
  X,
} from 'lucide-react';
import { apiJson, type ProjectItem } from '../../api/client';
import {
  projectCreationKey,
  readProjectCreation,
  type PendingProjectCreation,
} from './projectCreationState';

export function WorkspaceProjectManager({
  token,
  scope,
  projects,
  onChanged,
  onDeleted,
}: {
  token: string;
  scope: string;
  projects: ProjectItem[];
  onChanged: (project: ProjectItem) => void;
  onDeleted?: (projectId: string) => void;
}) {
  const [pending, setPending] = useState(() => readProjectCreation(window.sessionStorage, scope));
  const [showCreate, setShowCreate] = useState(Boolean(pending));
  const [createName, setCreateName] = useState(pending?.name ?? '');
  const [createDesc, setCreateDesc] = useState('');
  const [createPublic, setCreatePublic] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingName, setEditingName] = useState('');
  const [editingDesc, setEditingDesc] = useState('');
  const [editingPublic, setEditingPublic] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>();

  const requestId = pending?.requestId;

  function clearPending() {
    try {
      window.sessionStorage.removeItem(projectCreationKey(scope));
    } catch {
      // 重试编号仍可安全回放，清理失败不应把已确认的创建变成失败。
    }
    setPending(undefined);
  }

  async function handleCreate() {
    if (busy || !createName.trim()) return;
    const retryId = requestId || crypto.randomUUID();
    const draft: PendingProjectCreation = pending ?? { requestId: retryId, name: createName.trim() };
    try {
      // 必须先保存申请，再提交副作用请求，刷新后继续使用同一份登记。
      window.sessionStorage.setItem(projectCreationKey(scope), JSON.stringify(draft));
    } catch {
      setNotice({ text: '浏览器无法保存重试记录，未提交创建申请。', error: true });
      return;
    }
    setPending(draft);
    setNotice(undefined);
    setBusy(true);
    try {
      const project = await apiJson<ProjectItem>('/api/v1/workspace/projects', token, {
        method: 'POST',
        body: JSON.stringify({
          name: draft.name,
          description: createDesc.trim(),
          is_public: createPublic,
          request_id: retryId,
        }),
      });
      onChanged(project);
      clearPending();
      setCreateName('');
      setCreateDesc('');
      setCreatePublic(false);
      setShowCreate(false);
      setNotice({
        text: `已创建${project.is_public ? '空间可见' : '私密'}知识库「${project.name}」。`,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : '';
      // 权限拒绝也可能发生在重试阶段，保留先前已提交的申请。
      if (!pending && /^HTTP (400|403|404|409|422):/.test(message)) clearPending();
      setNotice({ text: '未能确认创建，请按原申请重试或刷新列表核对。', error: true });
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveEdit(id: string) {
    if (busy || !editingName.trim()) return;
    setNotice(undefined);
    setBusy(true);
    try {
      const project = await apiJson<ProjectItem>(
        `/api/v1/workspace/projects/${encodeURIComponent(id)}`,
        token,
        {
          method: 'PATCH',
          body: JSON.stringify({
            name: editingName.trim(),
            description: editingDesc.trim(),
            is_public: editingPublic,
          }),
        }
      );
      onChanged(project);
      setEditingId(null);
      setEditingName('');
      setEditingDesc('');
      setNotice({ text: `已保存知识库「${project.name}」设置。` });
    } catch {
      setNotice({ text: '未能确认保存，请核对后重试。', error: true });
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(project: ProjectItem) {
    if (!window.confirm(`确认删除空知识库「${project.name}」吗？若库内仍有活跃文档，系统将拒绝删除。`)) {
      return;
    }
    setBusy(true);
    setNotice(undefined);
    try {
      await apiJson<{ status: string; id: string }>(
        `/api/v1/workspace/projects/${encodeURIComponent(project.id)}`,
        token,
        { method: 'DELETE' }
      );
      onDeleted?.(project.id);
      setNotice({ text: `已删除空知识库「${project.name}」。` });
    } catch (err) {
      const msg = err instanceof Error ? err.message : '删除失败，请稍后重试。';
      setNotice({ text: msg, error: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            知识库空间
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              {projects.length} 个
            </span>
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            默认私密（仅被授权成员可见），也可由管理员切换为空间内全部成员可见。
          </p>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setShowCreate((prev) => (pending ? true : !prev));
            setNotice(undefined);
          }}
          className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-medium text-white shadow-xs hover:bg-slate-800 disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" />
          {pending ? '恢复待确认创建' : '新建知识库'}
        </button>
      </div>

      {notice && (
        <div
          role={notice.error ? 'alert' : 'status'}
          className={`rounded-xl border px-3.5 py-2.5 text-xs ${
            notice.error
              ? 'border-amber-200 bg-amber-50 text-amber-800'
              : 'border-emerald-200 bg-emerald-50 text-emerald-800'
          }`}
        >
          {notice.text}
        </div>
      )}

      {(showCreate || pending) && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void handleCreate();
          }}
          className="space-y-3 rounded-xl border border-indigo-100 bg-indigo-50/50 p-4"
        >
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <label className="grid gap-1 text-xs font-medium text-slate-700">
              {pending ? '待确认的知识库名称（可原样重试）' : '知识库名称'}
              <input
                value={createName}
                readOnly={busy || Boolean(pending)}
                required
                maxLength={200}
                placeholder="例如：产品方案库、售后排障库"
                onChange={(event) => setCreateName(event.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 outline-none focus:border-indigo-400"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-slate-700">
              知识库描述（选填）
              <input
                value={createDesc}
                disabled={busy}
                maxLength={500}
                placeholder="一句话说明存放哪类资料"
                onChange={(event) => setCreateDesc(event.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 outline-none focus:border-indigo-400"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-slate-700">
              可见范围
              <select
                value={createPublic ? 'public' : 'private'}
                disabled={busy}
                onChange={(event) => setCreatePublic(event.target.value === 'public')}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              >
                <option value="private">私密（仅被授权成员可见）</option>
                <option value="public">空间内可见（全部成员可读）</option>
              </select>
            </label>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="submit"
              disabled={busy || !createName.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {pending ? <RotateCcw className="h-3.5 w-3.5" /> : <Check className="h-3.5 w-3.5" />}
              {busy ? '处理中…' : pending ? '重试创建' : '确认创建'}
            </button>
            {!pending && (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setShowCreate(false);
                  setCreateName('');
                  setCreateDesc('');
                  setCreatePublic(false);
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600 hover:bg-slate-50"
              >
                <X className="h-3.5 w-3.5" />
                取消
              </button>
            )}
          </div>
        </form>
      )}

      {projects.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-6 text-center text-xs text-slate-500">
          当前还没有可管理的知识库，点击右上角「新建知识库」开始创建。
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {projects.map((project) => {
            const isEditing = editingId === project.id;
            return (
              <div
                key={project.id}
                className="flex flex-col justify-between gap-2.5 rounded-xl border border-slate-200 bg-slate-50/40 p-3.5 transition hover:border-slate-300 hover:bg-white"
              >
                {isEditing ? (
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      void handleSaveEdit(project.id);
                    }}
                    className="space-y-2"
                  >
                    <input
                      autoFocus
                      value={editingName}
                      maxLength={200}
                      placeholder="知识库名称"
                      onChange={(event) => setEditingName(event.target.value)}
                      className="w-full rounded-lg border border-indigo-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 outline-none focus:ring-2 focus:ring-indigo-100"
                    />
                    <input
                      value={editingDesc}
                      maxLength={500}
                      placeholder="知识库描述（选填）"
                      onChange={(event) => setEditingDesc(event.target.value)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 outline-none focus:border-indigo-300"
                    />
                    <select
                      value={editingPublic ? 'public' : 'private'}
                      onChange={(event) => setEditingPublic(event.target.value === 'public')}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700"
                    >
                      <option value="private">私密（仅被授权成员可见）</option>
                      <option value="public">空间内可见（全部成员可读）</option>
                    </select>
                    <div className="flex items-center gap-1.5 pt-1">
                      <button
                        type="submit"
                        disabled={busy || !editingName.trim()}
                        className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                      >
                        <Check className="h-3 w-3" />
                        保存
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => setEditingId(null)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                      >
                        取消
                      </button>
                    </div>
                  </form>
                ) : (
                  <>
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                          {project.is_public ? (
                            <FolderOpen className="h-4 w-4" />
                          ) : (
                            <FolderLock className="h-4 w-4" />
                          )}
                        </span>
                        <div className="min-w-0">
                          <div className="truncate text-xs font-semibold text-slate-900" title={project.name}>
                            {project.name}
                          </div>
                          <span
                            className={`mt-0.5 inline-flex items-center rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                              project.is_public
                                ? 'bg-emerald-50 text-emerald-700'
                                : 'bg-slate-200/70 text-slate-600'
                            }`}
                          >
                            {project.is_public ? '空间内可见' : '私密'}
                          </span>
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-0.5">
                        <button
                          type="button"
                          title="编辑知识库"
                          disabled={busy}
                          onClick={() => {
                            setEditingId(project.id);
                            setEditingName(project.name);
                            setEditingDesc(project.description ?? '');
                            setEditingPublic(project.is_public);
                            setNotice(undefined);
                          }}
                          className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-50"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title="删除空知识库"
                          disabled={busy}
                          onClick={() => {
                            void handleDelete(project);
                          }}
                          className="rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600 disabled:opacity-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                    {project.description && (
                      <p className="line-clamp-2 text-[11px] leading-relaxed text-slate-500">
                        {project.description}
                      </p>
                    )}
                  </>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
