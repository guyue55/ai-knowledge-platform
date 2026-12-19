import { useState } from 'react';
import { apiJson, type ProjectItem } from '../../api/client';
import { projectCreationKey, readProjectCreation, type PendingProjectCreation } from './projectCreationState';

export function WorkspaceProjectManager({
  token, scope, projects, onChanged,
}: {
  token: string;
  scope: string;
  projects: ProjectItem[];
  onChanged: (project: ProjectItem) => void;
}) {
  const [editing, setEditing] = useState('');
  const [pending, setPending] = useState(() => readProjectCreation(window.sessionStorage, scope));
  const [openAfterRecovery] = useState(Boolean(pending));
  const [name, setName] = useState(pending?.name ?? '');
  const requestId = pending?.requestId;
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>();

  function clearPending() {
    try {
      window.sessionStorage.removeItem(projectCreationKey(scope));
    } catch {
      // 重试编号仍可安全回放，清理失败不应把已确认的创建变成失败。
    }
    setPending(undefined);
  }

  async function save() {
    if (busy || !name.trim()) return;
    const retryId = editing ? undefined : requestId || crypto.randomUUID();
    if (retryId) {
      const draft: PendingProjectCreation = pending ?? { requestId: retryId, name: name.trim() };
      try {
        // 必须先保存申请，再提交副作用请求，刷新后继续使用同一份登记。
        window.sessionStorage.setItem(projectCreationKey(scope), JSON.stringify(draft));
      } catch {
        setNotice({ text: '浏览器无法保存重试记录，未提交创建申请。', error: true });
        return;
      }
      setPending(draft);
    }
    setNotice(undefined);
    setBusy(true);
    try {
      const project = await apiJson<ProjectItem>(
        editing ? `/api/v1/workspace/projects/${encodeURIComponent(editing)}` : '/api/v1/workspace/projects',
        token,
        {
          method: editing ? 'PATCH' : 'POST',
          body: JSON.stringify({ name: pending?.name ?? name, ...(retryId ? { request_id: retryId } : {}) }),
        },
      );
      onChanged(project);
      setNotice({ text: editing ? `已将知识库命名为「${project.name}」。` : `已创建私密知识库「${project.name}」。` });
      if (retryId) clearPending();
      if (!editing) setName('');
    } catch (error) {
      const message = error instanceof Error ? error.message : '';
      // 权限拒绝也可能发生在重试阶段，保留先前已提交的申请。
      if (retryId && !pending && /^HTTP (400|403|404|409|422):/.test(message)) clearPending();
      setNotice({
        text: editing ? '未能确认改名，请核对当前名称后重试。' : '未能确认创建，请按原申请重试或刷新列表核对。',
        error: true,
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <details open={openAfterRecovery ? true : undefined} className="rounded-2xl border border-slate-200 bg-white p-4">
      <summary className="cursor-pointer text-sm font-semibold">管理知识库</summary>
      <form onSubmit={(event) => { event.preventDefault(); void save(); }} className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 text-sm">管理对象
          <select value={editing} disabled={busy || Boolean(requestId)} onChange={(event) => {
            const id = event.target.value;
            setEditing(id);
            setName(projects.find((project) => project.id === id)?.name ?? '');
            setNotice(undefined);
          }} className="rounded-lg border border-slate-300 p-2">
            <option value="">新建私密知识库</option>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-sm">知识库名称
          <input value={name} readOnly={busy || Boolean(requestId)} required maxLength={200}
            onChange={(event) => setName(event.target.value)} className="rounded-lg border border-slate-300 p-2" />
        </label>
        <button type="submit" disabled={busy || !name.trim()}
          className="w-fit rounded-lg bg-slate-900 px-3 py-2 text-sm text-white disabled:opacity-50">
          {busy ? '处理中…' : editing ? '保存名称' : requestId ? '重试创建' : '创建私密知识库'}
        </button>
        {notice && <p role={notice.error ? 'alert' : 'status'} className="text-sm text-slate-700">{notice.text}</p>}
      </form>
    </details>
  );
}
