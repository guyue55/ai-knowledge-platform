import { useState } from 'react';
import { Folder, FolderPlus, Pencil, Trash2 } from 'lucide-react';
import { apiJson, type FolderItem } from '../../api/client';

/**
 * 知识库目录筛选与管理条（仅在筛选单个知识库时展示）。
 * 支持按目录/根目录筛选文档，以及可写成员创建、重命名、删除空目录。
 */
export function WorkspaceFolderBar({
  token,
  projectId,
  folders,
  selectedFolderId,
  canEdit,
  onSelectFolder,
  onRefreshFolders,
  onNotice,
}: {
  token: string | undefined;
  projectId: string;
  folders: FolderItem[];
  selectedFolderId: string;
  canEdit: boolean;
  onSelectFolder: (folderId: string) => void;
  onRefreshFolders: () => Promise<void>;
  onNotice: (message: string) => void;
}) {
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');
  const [renaming, setRenaming] = useState(false);
  const [renameVal, setRenameVal] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const activeFolder =
    selectedFolderId && selectedFolderId !== '__root__'
      ? folders.find((f) => f.id === selectedFolderId) ?? null
      : null;

  const handleCreate = async () => {
    const trimmed = newName.trim();
    if (!token || !trimmed || busy) return;
    setBusy(true);
    setError('');
    try {
      const parentId = activeFolder ? activeFolder.id : null;
      await apiJson(`/api/v1/workspace/projects/${encodeURIComponent(projectId)}/folders`, token, {
        method: 'POST',
        body: JSON.stringify({ name: trimmed, parent_id: parentId }),
      });
      setNewName('');
      setCreating(false);
      await onRefreshFolders();
      onNotice(`已创建目录「${trimmed}」。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建目录失败');
    } finally {
      setBusy(false);
    }
  };

  const handleRename = async () => {
    const trimmed = renameVal.trim();
    if (!token || !activeFolder || !trimmed || busy) return;
    setBusy(true);
    setError('');
    try {
      await apiJson(`/api/v1/workspace/folders/${encodeURIComponent(activeFolder.id)}`, token, {
        method: 'PATCH',
        body: JSON.stringify({ name: trimmed }),
      });
      setRenaming(false);
      await onRefreshFolders();
      onNotice(`已将目录重命名为「${trimmed}」。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '重命名目录失败');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!token || !activeFolder || busy) return;
    if (!window.confirm(`确认删除空目录「${activeFolder.name}」吗？`)) return;
    setBusy(true);
    setError('');
    try {
      await apiJson(`/api/v1/workspace/folders/${encodeURIComponent(activeFolder.id)}`, token, {
        method: 'DELETE',
      });
      onSelectFolder('');
      await onRefreshFolders();
      onNotice(`已删除目录「${activeFolder.name}」。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除目录失败（请先移走目录内文档或子目录）');
    } finally {
      setBusy(false);
    }
  };

  // 构建简洁的两级/多级缩进展示顺序（防御循环引用）
  const orderedFolders: { item: FolderItem; depth: number }[] = [];
  const byParent = new Map<string, FolderItem[]>();
  for (const f of folders) {
    const key = f.parent_id && folders.some((x) => x.id === f.parent_id) ? f.parent_id : '__top__';
    const list = byParent.get(key) ?? [];
    list.push(f);
    byParent.set(key, list);
  }
  const visited = new Set<string>();
  const walk = (parentKey: string, depth: number) => {
    for (const item of byParent.get(parentKey) ?? []) {
      if (visited.has(item.id)) continue;
      visited.add(item.id);
      orderedFolders.push({ item, depth });
      walk(item.id, depth + 1);
    }
  };
  walk('__top__', 0);

  return (
    <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2.5 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="mr-1 inline-flex items-center gap-1 font-medium text-slate-600">
            <Folder className="h-3.5 w-3.5 text-indigo-500" />
            目录：
          </span>
          <button
            type="button"
            onClick={() => onSelectFolder('')}
            className={`h-7 rounded-lg px-2.5 text-[11px] font-medium transition ${
              selectedFolderId === ''
                ? 'bg-slate-900 text-white'
                : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            全部
          </button>
          <button
            type="button"
            onClick={() => onSelectFolder('__root__')}
            className={`h-7 rounded-lg px-2.5 text-[11px] font-medium transition ${
              selectedFolderId === '__root__'
                ? 'bg-slate-900 text-white'
                : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            未归档根目录
          </button>
          {orderedFolders.map(({ item, depth }) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onSelectFolder(item.id);
                setRenaming(false);
                setError('');
              }}
              className={`h-7 rounded-lg px-2.5 text-[11px] font-medium transition ${
                selectedFolderId === item.id
                  ? 'bg-indigo-600 text-white'
                  : 'border border-slate-200 bg-white text-slate-700 hover:border-indigo-300 hover:bg-indigo-50/50'
              }`}
            >
              {depth > 0 ? `${'└ '.repeat(Math.min(depth, 3))}` : ''}
              {item.name}
            </button>
          ))}
        </div>

        {canEdit && (
          <div className="flex items-center gap-1.5">
            {activeFolder && (
              <>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setRenaming((v) => !v);
                    setRenameVal(activeFolder.name);
                    setCreating(false);
                    setError('');
                  }}
                  className="inline-flex h-7 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                >
                  <Pencil className="h-3 w-3" /> 重命名
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleDelete()}
                  className="inline-flex h-7 items-center gap-1 rounded-lg border border-rose-200 bg-white px-2 text-[11px] text-rose-600 hover:bg-rose-50 disabled:opacity-50"
                >
                  <Trash2 className="h-3 w-3" /> 删除目录
                </button>
              </>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setCreating((v) => !v);
                setRenaming(false);
                setError('');
              }}
              className="inline-flex h-7 items-center gap-1 rounded-lg border border-indigo-200 bg-white px-2.5 text-[11px] font-medium text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
            >
              <FolderPlus className="h-3 w-3" />
              {activeFolder ? '新建子目录' : '新建目录'}
            </button>
          </div>
        )}
      </div>

      {creating && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleCreate();
          }}
          className="flex flex-wrap items-center gap-2 pt-1"
        >
          <input
            value={newName}
            maxLength={120}
            autoFocus
            onChange={(e) => setNewName(e.target.value)}
            placeholder={activeFolder ? `在「${activeFolder.name}」下新建子目录` : '输入目录名称（如：排障 SOP）'}
            className="h-8 w-64 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-900"
          />
          <button
            type="submit"
            disabled={busy || !newName.trim()}
            className="h-8 rounded-lg bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            创建
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setCreating(false);
              setNewName('');
            }}
            className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-600 hover:bg-slate-50"
          >
            取消
          </button>
        </form>
      )}

      {renaming && activeFolder && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleRename();
          }}
          className="flex flex-wrap items-center gap-2 pt-1"
        >
          <input
            value={renameVal}
            maxLength={120}
            autoFocus
            onChange={(e) => setRenameVal(e.target.value)}
            placeholder="输入新目录名称"
            className="h-8 w-64 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-900"
          />
          <button
            type="submit"
            disabled={busy || !renameVal.trim()}
            className="h-8 rounded-lg bg-indigo-600 px-3 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            保存
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setRenaming(false)}
            className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-600 hover:bg-slate-50"
          >
            取消
          </button>
        </form>
      )}

      {error && (
        <p role="alert" className="text-[11px] text-rose-700">
          {error}
        </p>
      )}
    </div>
  );
}
