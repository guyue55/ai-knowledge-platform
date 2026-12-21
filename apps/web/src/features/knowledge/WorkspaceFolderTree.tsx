import { useState } from 'react';
import { Folder, FolderOpen, FolderPlus, Pencil, Trash2 } from 'lucide-react';
import { apiJson, type FolderItem } from '../../api/client';
import { useConfirm } from '../../components/ui/ConfirmDialog';

/**
 * 纵向目录树组件（嵌在左侧分栏当前选中知识库下方）。
 * 支持按目录/未分类筛选文档，以及可写成员创建、重命名、删除空目录。
 */
export function WorkspaceFolderTree({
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
  const confirm = useConfirm();
  const [newName, setNewName] = useState('');
  const [renamingId, setRenamingId] = useState<string | null>(null);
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
      await apiJson(`/api/v1/workspace/projects/${encodeURIComponent(projectId)}/folders`, token, {
        method: 'POST',
        body: JSON.stringify({ name: trimmed, parent_id: activeFolder ? activeFolder.id : null }),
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

  const handleRename = async (folderId: string) => {
    const trimmed = renameVal.trim();
    if (!token || !trimmed || busy) return;
    setBusy(true);
    setError('');
    try {
      await apiJson(`/api/v1/workspace/folders/${encodeURIComponent(folderId)}`, token, {
        method: 'PATCH',
        body: JSON.stringify({ name: trimmed }),
      });
      setRenamingId(null);
      await onRefreshFolders();
      onNotice(`已将目录重命名为「${trimmed}」。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '重命名目录失败');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (folder: FolderItem) => {
    if (!token || busy) return;
    const ok = await confirm({
      title: '删除空目录',
      description: `确认删除空目录「${folder.name}」吗？`,
      confirmText: '确认删除',
      tone: 'danger',
    });
    if (!ok) return;
    setBusy(true);
    setError('');
    try {
      await apiJson(`/api/v1/workspace/folders/${encodeURIComponent(folder.id)}`, token, {
        method: 'DELETE',
      });
      if (selectedFolderId === folder.id) onSelectFolder('');
      await onRefreshFolders();
      onNotice(`已删除目录「${folder.name}」。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除目录失败（请先移走目录内文档或子目录）');
    } finally {
      setBusy(false);
    }
  };

  // 构建多级缩进顺序（防御异常环路）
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
    <div className="mt-1 ml-3 border-l border-slate-200 pl-2 space-y-0.5">
      <button
        type="button"
        onClick={() => onSelectFolder('__root__')}
        className={`flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-[11px] transition ${
          selectedFolderId === '__root__'
            ? 'bg-indigo-50 font-medium text-indigo-700'
            : 'text-slate-600 hover:bg-slate-100'
        }`}
      >
        <FolderOpen className="h-3 w-3 shrink-0 opacity-70" />
        <span className="truncate">未分类</span>
      </button>

      {orderedFolders.map(({ item, depth }) => {
        const isActive = selectedFolderId === item.id;
        if (renamingId === item.id) {
          return (
            <form
              key={item.id}
              onSubmit={(e) => {
                e.preventDefault();
                void handleRename(item.id);
              }}
              className="flex items-center gap-1 py-0.5"
              style={{ paddingLeft: `${Math.min(depth, 3) * 10}px` }}
            >
              <input
                value={renameVal}
                maxLength={120}
                autoFocus
                onChange={(e) => setRenameVal(e.target.value)}
                className="h-7 min-w-0 flex-1 rounded-md border border-indigo-300 bg-white px-2 text-[11px] text-slate-900 outline-none"
              />
              <button
                type="submit"
                disabled={busy || !renameVal.trim()}
                className="h-7 rounded-md bg-indigo-600 px-2 text-[11px] text-white disabled:opacity-50"
              >
                保存
              </button>
              <button
                type="button"
                onClick={() => setRenamingId(null)}
                className="h-7 rounded-md px-1.5 text-[11px] text-slate-500 hover:bg-slate-100"
              >
                取消
              </button>
            </form>
          );
        }
        return (
          <div
            key={item.id}
            className={`group flex items-center justify-between gap-1 rounded-lg px-2 py-1.5 text-[11px] transition ${
              isActive ? 'bg-indigo-50 font-medium text-indigo-700' : 'text-slate-600 hover:bg-slate-100'
            }`}
            style={{ paddingLeft: `${8 + Math.min(depth, 3) * 10}px` }}
          >
            <button
              type="button"
              onClick={() => {
                onSelectFolder(item.id);
                setError('');
              }}
              className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
              title={item.name}
            >
              <Folder className="h-3 w-3 shrink-0 opacity-75" />
              <span className="truncate">{item.name}</span>
            </button>
            {canEdit && (
              <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                <button
                  type="button"
                  title="重命名目录"
                  aria-label={`重命名目录 ${item.name}`}
                  onClick={() => {
                    setRenamingId(item.id);
                    setRenameVal(item.name);
                    setCreating(false);
                    setError('');
                  }}
                  className="rounded p-0.5 text-slate-400 hover:bg-white hover:text-indigo-600"
                >
                  <Pencil className="h-2.5 w-2.5" />
                </button>
                <button
                  type="button"
                  title="删除空目录"
                  aria-label={`删除空目录 ${item.name}`}
                  onClick={() => void handleDelete(item)}
                  className="rounded p-0.5 text-slate-400 hover:bg-white hover:text-rose-600"
                >
                  <Trash2 className="h-2.5 w-2.5" />
                </button>
              </div>
            )}
          </div>
        );
      })}

      {canEdit && (
        creating ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleCreate();
            }}
            className="space-y-1.5 pt-1"
          >
            <input
              value={newName}
              maxLength={120}
              autoFocus
              onChange={(e) => setNewName(e.target.value)}
              placeholder={activeFolder ? `在「${activeFolder.name}」下新建` : '输入目录名称'}
              className="h-7 w-full rounded-md border border-indigo-300 bg-white px-2 text-[11px] text-slate-900 outline-none"
            />
            <div className="flex items-center gap-1">
              <button
                type="submit"
                disabled={busy || !newName.trim()}
                className="h-6 rounded-md bg-slate-900 px-2 text-[11px] text-white disabled:opacity-50"
              >
                创建
              </button>
              <button
                type="button"
                onClick={() => {
                  setCreating(false);
                  setNewName('');
                }}
                className="h-6 rounded-md border border-slate-200 bg-white px-2 text-[11px] text-slate-600"
              >
                取消
              </button>
            </div>
          </form>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setCreating(true);
              setRenamingId(null);
              setError('');
            }}
            className="mt-0.5 flex w-full items-center gap-1.5 rounded-lg px-2 py-1 text-left text-[11px] text-indigo-600 hover:bg-indigo-50/70 disabled:opacity-50"
          >
            <FolderPlus className="h-3 w-3 shrink-0" />
            <span>{activeFolder ? '新建子目录' : '新建目录'}</span>
          </button>
        )
      )}

      {error && (
        <p role="alert" className="px-2 pt-1 text-[11px] text-rose-700">
          {error}
        </p>
      )}
    </div>
  );
}
