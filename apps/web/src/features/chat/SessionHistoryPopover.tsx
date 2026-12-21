import { useEffect, useRef, useState } from 'react';
import { Check, History, Pencil, Search, Trash2, X } from 'lucide-react';
import { useConfirm } from '../../components/ui/ConfirmDialog';

export interface ChatSessionItem {
  id: string;
  title: string;
  updated_at?: string | null;
}

function formatSessionTime(iso?: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const mo = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${mo}-${day} ${hh}:${mm}`;
}

/**
 * 历史会话管理浮层（替代顶栏原生下拉框与孤立删除按钮）。
 * 支持关键词搜索、切换、行内重命名与删除，保持顶栏宽度始终稳定。
 */
export function SessionHistoryPopover({
  sessions,
  activeSessionId,
  disabled,
  onSelect,
  onRename,
  onDelete,
}: {
  sessions: ChatSessionItem[];
  activeSessionId: string;
  disabled?: boolean;
  onSelect: (sessionId: string) => void;
  onRename: (sessionId: string, title: string) => Promise<void>;
  onDelete: (sessionId: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const confirm = useConfirm();
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
        setEditingId(null);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        setEditingId(null);
      }
    };
    window.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const filtered = query.trim()
    ? sessions.filter((s) => s.title.toLowerCase().includes(query.trim().toLowerCase()))
    : sessions;

  const commitRename = async (sid: string) => {
    const trimmed = editTitle.trim();
    if (!trimmed || busyId) return;
    setBusyId(sid);
    try {
      await onRename(sid, trimmed);
      setEditingId(null);
    } catch {
      // 重命名失败时保留编辑框与用户输入，便于直接重试
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((prev) => !prev)}
        className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium transition ${
          open
            ? 'border-indigo-300 bg-indigo-50 text-indigo-700'
            : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
        } disabled:opacity-50`}
      >
        <History className="h-3.5 w-3.5" />
        <span>历史会话</span>
        {sessions.length > 0 && (
          <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-slate-500">
            {sessions.length}
          </span>
        )}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="历史会话列表"
          className="fixed inset-x-4 top-20 z-30 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl sm:absolute sm:inset-x-auto sm:right-0 sm:top-10 sm:w-80 sm:max-w-[calc(100vw-2rem)]"
        >
          <div className="flex items-center gap-2 border-b border-slate-100 px-3 py-2">
            <Search className="h-3.5 w-3.5 shrink-0 text-slate-400" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索历史会话…"
              className="h-6 min-w-0 flex-1 bg-transparent text-xs text-slate-800 outline-none placeholder:text-slate-400"
            />
            {query && (
              <button
                type="button"
                aria-label="清空搜索"
                onClick={() => setQuery('')}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>

          <div className="max-h-72 overflow-y-auto p-1.5 space-y-0.5">
            {filtered.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">
                {sessions.length === 0 ? '暂无历史会话' : '未找到匹配的会话'}
              </p>
            ) : (
              filtered.map((s) => {
                const isActive = s.id === activeSessionId;
                const isEditing = editingId === s.id;
                if (isEditing) {
                  return (
                    <form
                      key={s.id}
                      onSubmit={(e) => {
                        e.preventDefault();
                        void commitRename(s.id);
                      }}
                      className="flex items-center gap-1 rounded-xl bg-indigo-50/70 px-2 py-1.5"
                    >
                      <input
                        autoFocus
                        value={editTitle}
                        maxLength={200}
                        onChange={(e) => setEditTitle(e.target.value)}
                        className="h-7 min-w-0 flex-1 rounded-md border border-indigo-300 bg-white px-2 text-xs text-slate-900 outline-none"
                      />
                      <button
                        type="submit"
                        aria-label="保存标题"
                        disabled={busyId === s.id || !editTitle.trim()}
                        className="inline-flex h-7 w-7 items-center justify-center rounded-md bg-indigo-600 text-white disabled:opacity-50"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        aria-label="取消重命名"
                        onClick={() => setEditingId(null)}
                        className="inline-flex h-7 w-7 items-center justify-center rounded-md text-slate-500 hover:bg-white"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </form>
                  );
                }
                return (
                  <div
                    key={s.id}
                    className={`group flex items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-xs transition ${
                      isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        onSelect(s.id);
                        setOpen(false);
                      }}
                      className="min-w-0 flex-1 text-left"
                    >
                      <div className={`truncate ${isActive ? 'font-semibold' : 'font-medium'}`}>
                        {s.title}
                      </div>
                      {s.updated_at && (
                        <div className="mt-0.5 text-[10px] tabular-nums text-slate-400">
                          {formatSessionTime(s.updated_at)}
                        </div>
                      )}
                    </button>
                    <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                      <button
                        type="button"
                        aria-label={`重命名 ${s.title}`}
                        title="重命名"
                        disabled={disabled || busyId === s.id}
                        onClick={() => {
                          setEditingId(s.id);
                          setEditTitle(s.title);
                        }}
                        className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-indigo-600 disabled:opacity-40"
                      >
                        <Pencil className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        aria-label={`删除 ${s.title}`}
                        title="删除会话"
                        disabled={disabled || busyId === s.id}
                        onClick={async () => {
                          const ok = await confirm({
                            title: '删除会话',
                            description: `确认删除会话「${s.title}」及其全部消息吗？删除后无法恢复。`,
                            confirmText: '确认删除',
                            tone: 'danger',
                          });
                          if (!ok) return;
                          setBusyId(s.id);
                          try {
                            await onDelete(s.id);
                          } finally {
                            setBusyId(null);
                          }
                        }}
                        className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-rose-600 disabled:opacity-40"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
