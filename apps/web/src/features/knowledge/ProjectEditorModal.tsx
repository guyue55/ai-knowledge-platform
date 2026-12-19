import { useEffect, useState } from 'react';
import { RotateCcw, X } from 'lucide-react';
import { apiJson, type ProjectItem } from '../../api/client';
import {
  projectCreationKey,
  readProjectCreation,
  type PendingProjectCreation,
} from './projectCreationState';

/**
 * 知识库新建 / 编辑弹窗（居中对话框）。
 * 新建时复用 sessionStorage 待确认申请恢复机制，刷新或网络抖动后可安全原样重试。
 */
export function ProjectEditorModal({
  open,
  mode,
  project,
  token,
  scope,
  onClose,
  onSaved,
}: {
  open: boolean;
  mode: 'create' | 'edit';
  project?: ProjectItem | null;
  token: string;
  scope: string;
  onClose: () => void;
  onSaved: (saved: ProjectItem, message: string) => void;
}) {
  const [pending, setPending] = useState<PendingProjectCreation | undefined>(() =>
    readProjectCreation(window.sessionStorage, scope),
  );
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [isPublic, setIsPublic] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    setError('');
    if (mode === 'edit' && project) {
      setName(project.name);
      setDescription(project.description ?? '');
      setIsPublic(Boolean(project.is_public));
    } else {
      const existing = readProjectCreation(window.sessionStorage, scope);
      setPending(existing);
      setName(existing?.name ?? '');
      setDescription('');
      setIsPublic(false);
    }
  }, [open, mode, project, scope]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, busy, onClose]);

  if (!open) return null;

  function clearPending() {
    try {
      window.sessionStorage.removeItem(projectCreationKey(scope));
    } catch {
      // 清理失败不应将已确认成功的结果变为失败
    }
    setPending(undefined);
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy || !name.trim()) return;
    setError('');
    setBusy(true);

    if (mode === 'edit' && project) {
      try {
        const updated = await apiJson<ProjectItem>(
          `/api/v1/workspace/projects/${encodeURIComponent(project.id)}`,
          token,
          {
            method: 'PATCH',
            body: JSON.stringify({
              name: name.trim(),
              description: description.trim(),
              is_public: isPublic,
            }),
          },
        );
        onSaved(updated, `已保存知识库「${updated.name}」设置。`);
        onClose();
      } catch (err) {
        setError(err instanceof Error ? err.message : '未能确认保存，请核对后重试。');
      } finally {
        setBusy(false);
      }
      return;
    }

    const retryId = pending?.requestId || crypto.randomUUID();
    const draft: PendingProjectCreation = pending ?? { requestId: retryId, name: name.trim() };
    try {
      // 必须先保存申请，再提交副作用请求，确保刷新后继续使用同一份登记编号。
      window.sessionStorage.setItem(projectCreationKey(scope), JSON.stringify(draft));
    } catch {
      setError('浏览器无法保存重试记录，未提交创建申请。');
      setBusy(false);
      return;
    }
    setPending(draft);
    try {
      const created = await apiJson<ProjectItem>('/api/v1/workspace/projects', token, {
        method: 'POST',
        body: JSON.stringify({
          name: draft.name,
          description: description.trim(),
          is_public: isPublic,
          request_id: retryId,
        }),
      });
      clearPending();
      onSaved(created, `已创建${created.is_public ? '空间可见' : '私密'}知识库「${created.name}」。`);
      onClose();
    } catch (err) {
      const message = err instanceof Error ? err.message : '';
      if (!pending && /^HTTP (400|403|404|409|422):/.test(message)) clearPending();
      setError('未能确认创建，请按原申请重试或刷新列表核对。');
    } finally {
      setBusy(false);
    }
  };

  const isRetryCreate = mode === 'create' && Boolean(pending);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
      onClick={() => {
        if (!busy) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="project-editor-title"
        className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-xl space-y-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="project-editor-title" className="text-sm font-semibold text-slate-900">
              {mode === 'edit' ? '编辑知识库' : isRetryCreate ? '恢复待确认创建' : '新建知识库'}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              {mode === 'edit'
                ? '修改名称、描述或调整空间内可见范围。'
                : '默认私密（仅被授权成员可见），也可设为空间内全部成员可读。'}
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭知识库弹窗"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
          <label className="grid gap-1.5 text-xs font-medium text-slate-700">
            {isRetryCreate ? '待确认的知识库名称（可原样重试）' : '知识库名称'}
            <input
              autoFocus
              value={name}
              readOnly={busy || isRetryCreate}
              required
              maxLength={200}
              placeholder="例如：产品方案库、售后排障库"
              onChange={(e) => setName(e.target.value)}
              className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs font-normal text-slate-900 outline-none focus:border-indigo-400"
            />
          </label>
          <label className="grid gap-1.5 text-xs font-medium text-slate-700">
            知识库描述（选填）
            <input
              value={description}
              disabled={busy}
              maxLength={500}
              placeholder="一句话说明存放哪类资料"
              onChange={(e) => setDescription(e.target.value)}
              className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs font-normal text-slate-900 outline-none focus:border-indigo-400"
            />
          </label>
          <label className="grid gap-1.5 text-xs font-medium text-slate-700">
            可见范围
            <select
              value={isPublic ? 'public' : 'private'}
              disabled={busy}
              onChange={(e) => setIsPublic(e.target.value === 'public')}
              className="h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs font-normal text-slate-900"
            >
              <option value="private">私密（仅被授权成员可见）</option>
              <option value="public">空间内可见（全部成员可读）</option>
            </select>
          </label>

          {error && (
            <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              {error}
            </p>
          )}

          <div className="flex items-center justify-between gap-2 pt-2">
            <div>
              {isRetryCreate && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    clearPending();
                    setName('');
                    setError('');
                    onClose();
                  }}
                  className="inline-flex h-8 items-center gap-1 rounded-lg px-2 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-700"
                >
                  <RotateCcw className="h-3 w-3" /> 放弃重试
                </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={onClose}
                className="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={busy || !name.trim()}
                className="h-8 rounded-lg bg-slate-900 px-4 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {busy ? '提交中…' : mode === 'edit' ? '保存设置' : isRetryCreate ? '重试创建' : '创建知识库'}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
