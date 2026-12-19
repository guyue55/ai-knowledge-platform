import { useState } from 'react';
import { apiJson, type ProjectItem } from '../../api/client';

export function WorkspaceProjectManager({
  token, projects, onChanged,
}: {
  token: string;
  projects: ProjectItem[];
  onChanged: (project: ProjectItem) => void;
}) {
  const [editing, setEditing] = useState('');
  const [name, setName] = useState('');
  const [requestId, setRequestId] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>();

  async function save() {
    if (busy || !name.trim()) return;
    const retryId = editing ? undefined : requestId || crypto.randomUUID();
    if (retryId) setRequestId(retryId);
    setNotice(undefined);
    setBusy(true);
    try {
      const project = await apiJson<ProjectItem>(
        editing ? `/api/v1/workspace/projects/${encodeURIComponent(editing)}` : '/api/v1/workspace/projects',
        token,
        {
          method: editing ? 'PATCH' : 'POST',
          body: JSON.stringify({ name, ...(retryId ? { request_id: retryId } : {}) }),
        },
      );
      onChanged(project);
      setNotice({ text: editing ? `已将知识库命名为「${project.name}」。` : `已创建私密知识库「${project.name}」。` });
      setRequestId('');
      if (!editing) setName('');
    } catch (error) {
      const message = error instanceof Error ? error.message : '';
      // 只在服务端明确拒绝时释放重试编号，网络中断后继续恢复同一份申请。
      if (/^HTTP (400|403|404|409|422):/.test(message)) setRequestId('');
      setNotice({
        text: editing ? '未能确认改名，请核对当前名称后重试。' : '未能确认创建，请按原申请重试或刷新列表核对。',
        error: true,
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="rounded-2xl border border-slate-200 bg-white p-4">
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
