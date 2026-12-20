import { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, FileText, Trash2, UploadCloud, X } from 'lucide-react';
import { apiJson, type ProjectItem } from '../../api/client';
import { formatIngestMode } from '../../api/documentLabels';

type ImportTab = 'upload' | 'paste';
type IngestMode = 'auto' | 'raw' | 'distill';

interface StoredDraft {
  projectId: string;
  title: string;
  content: string;
  mode: IngestMode;
  tab: ImportTab;
}

interface FileTask {
  id: string;
  file: File;
  status: 'pending' | 'uploading' | 'done' | 'discarded' | 'error';
  message?: string;
}

const SUPPORTED_EXTS = ['.md', '.markdown', '.txt', '.csv', '.json', '.html', '.htm', '.pdf', '.docx'];

function formatReason(reason?: unknown): string {
  const raw = String(reason ?? '');
  if (!raw) return '';
  if (raw === 'no_actionable_conclusion') return '未识别到排查结论或处理步骤，可切换为「原文保留」重试';
  if (raw === 'low_signal_or_small_talk') return '内容过短或仅含寒暄，未入库';
  if (raw === 'empty_content') return '提取正文为空';
  if (raw.startsWith('unresolved_status:')) return '工单尚未完结，已跳过';
  return raw;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function draftStorageKey(userScope?: string): string {
  return `aikb:import-draft:${userScope || 'default'}`;
}

export function KnowledgeImportModal({
  open,
  onClose,
  token,
  userScope,
  projects,
  projectError,
  initialProjectId,
  draft,
  onClearDraft,
  onImported,
}: {
  open: boolean;
  onClose: () => void;
  token: string | undefined;
  userScope?: string;
  projects: ProjectItem[];
  projectError?: boolean;
  initialProjectId?: string;
  draft?: { title: string; content: string } | null;
  onClearDraft?: () => void;
  onImported: (message: string) => void | Promise<void>;
}) {
  const [tab, setTab] = useState<ImportTab>('upload');
  const [projectId, setProjectId] = useState(initialProjectId || '');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [mode, setMode] = useState<IngestMode>('auto');
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [files, setFiles] = useState<FileTask[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: 'error' | 'info' | 'success'; text: string } | null>(null);
  const [draftRestored, setDraftRestored] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const wasOpenRef = useRef(false);
  const [hydratedKey, setHydratedKey] = useState<string | null>(null);
  const storageKey = draftStorageKey(userScope);

  // 按空间+账号恢复草稿，避免刷新或切页丢失填写内容
  useEffect(() => {
    try {
      const raw = sessionStorage.getItem(storageKey);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<StoredDraft>;
        setProjectId(parsed.projectId ?? '');
        setTitle(typeof parsed.title === 'string' ? parsed.title : '');
        setContent(typeof parsed.content === 'string' ? parsed.content : '');
        setMode(
          parsed.mode === 'auto' || parsed.mode === 'raw' || parsed.mode === 'distill'
            ? parsed.mode
            : 'auto',
        );
        setTab(parsed.tab === 'upload' || parsed.tab === 'paste' ? parsed.tab : 'upload');
        setDraftRestored(true);
      } else {
        setProjectId('');
        setTitle('');
        setContent('');
        setMode('auto');
        setTab('upload');
        setDraftRestored(false);
      }
    } catch {
      setDraftRestored(false);
    } finally {
      setHydratedKey(storageKey);
    }
  }, [storageKey]);

  // 弹窗打开时优先跟随左侧当前选中的知识库（仅在无正文草稿且无待上传/失败文件时覆盖，防止误导或破坏已选队列目标）
  useEffect(() => {
    const justOpened = open && !wasOpenRef.current;
    wasOpenRef.current = open;
    if (hydratedKey !== storageKey) return;
    const hasActiveFiles = files.some(
      (f) => f.status === 'pending' || f.status === 'uploading' || f.status === 'error',
    );
    if (justOpened && initialProjectId && !title.trim() && !content.trim() && !hasActiveFiles) {
      setProjectId(initialProjectId);
    } else if (!projectId && initialProjectId) {
      setProjectId(initialProjectId);
    }
  }, [open, hydratedKey, storageKey, initialProjectId, projectId, title, content, files]);

  useEffect(() => {
    if (!draft) return;
    setTab('paste');
    setTitle(draft.title);
    setContent(draft.content);
    setFeedback({ kind: 'info', text: '已从 AI 问答台带入草稿，确认目标知识库后即可入库' });
    onClearDraft?.();
  }, [draft, onClearDraft]);

  // 实时保存草稿到当前标签页 sessionStorage（等待当前 key 恢复完成后再写入，防止刷新首帧误清空）
  useEffect(() => {
    if (hydratedKey !== storageKey) return;
    try {
      const hasContent = Boolean(title.trim() || content.trim());
      if (!hasContent) {
        sessionStorage.removeItem(storageKey);
        setDraftRestored(false);
        return;
      }
      const payload: StoredDraft = { projectId, title, content, mode, tab };
      sessionStorage.setItem(storageKey, JSON.stringify(payload));
      setDraftRestored(true);
    } catch {
      // 忽略浏览器禁用存储
    }
  }, [storageKey, projectId, title, content, mode, tab]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, busy, onClose]);

  if (!open) return null;

  const appendFiles = (list: FileList | File[]) => {
    const incoming = Array.from(list);
    if (!incoming.length) return;
    const next: FileTask[] = [];
    const rejected: string[] = [];
    for (const file of incoming) {
      const lower = file.name.toLowerCase();
      const supported = SUPPORTED_EXTS.some((ext) => lower.endsWith(ext));
      if (!supported) {
        rejected.push(file.name);
        continue;
      }
      if (file.size > 10 * 1024 * 1024) {
        next.push({
          id: `${file.name}-${file.size}-${Math.random().toString(36).slice(2, 7)}`,
          file,
          status: 'error',
          message: '超过 10 MB 上限',
        });
        continue;
      }
      next.push({
        id: `${file.name}-${file.size}-${Math.random().toString(36).slice(2, 7)}`,
        file,
        status: 'pending',
      });
    }
    if (next.length) setFiles((prev) => [...prev, ...next]);
    if (rejected.length) {
      setFeedback({
        kind: 'error',
        text: `以下文件格式暂不支持：${rejected.join('、')}（当前支持 ${SUPPORTED_EXTS.join(' / ')}）`,
      });
    } else {
      setFeedback(null);
    }
  };

  const handleUploadAll = async () => {
    if (!projectId) {
      setFeedback({ kind: 'error', text: '请先选择目标知识库' });
      return;
    }
    const queue = files.filter((f) => f.status === 'pending' || f.status === 'error');
    if (!queue.length) return;
    setBusy(true);
    setFeedback(null);
    let okCount = 0;
    let skipCount = 0;
    let errCount = 0;
    let warnCount = 0;
    for (const task of queue) {
      setFiles((prev) =>
        prev.map((item) => (item.id === task.id ? { ...item, status: 'uploading', message: undefined } : item)),
      );
      try {
        const form = new FormData();
        form.append('project_id', projectId);
        form.append('ingest_mode', mode);
        form.append('file', task.file);
        const res = await fetch('/api/v1/workspace/ingest-file', {
          method: 'POST',
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          body: form,
        });
        if (!res.ok) {
          const text = await res.text();
          let detail = text;
          try {
            const parsed = JSON.parse(text) as { detail?: unknown };
            if (typeof parsed.detail === 'string') detail = parsed.detail;
          } catch {
            // 保留原始文本
          }
          throw new Error(detail || `HTTP ${res.status}`);
        }
        const data = (await res.json()) as Record<string, unknown>;
        const warnings = Array.isArray(data.warnings) ? data.warnings.map(String).filter(Boolean) : [];
        if (data.status === 'discarded') {
          skipCount += 1;
          setFiles((prev) =>
            prev.map((item) =>
              item.id === task.id
                ? { ...item, status: 'discarded', message: formatReason(data.reason) }
                : item,
            ),
          );
        } else {
          okCount += 1;
          if (warnings.length) warnCount += 1;
          const baseMsg = `已入库（${formatIngestMode(String(data.resolved_mode ?? mode))}）`;
          setFiles((prev) =>
            prev.map((item) =>
              item.id === task.id
                ? {
                    ...item,
                    status: 'done',
                    message: warnings.length ? `${baseMsg} · ${warnings.join('；')}` : baseMsg,
                  }
                : item,
            ),
          );
        }
      } catch (err) {
        errCount += 1;
        setFiles((prev) =>
          prev.map((item) =>
            item.id === task.id
              ? { ...item, status: 'error', message: err instanceof Error ? err.message : '上传失败' }
              : item,
          ),
        );
      }
    }
    setBusy(false);
    if (okCount > 0) {
      const summary = `已成功导入 ${okCount} 个文件${skipCount ? `，跳过 ${skipCount} 个` : ''}${errCount ? `，失败 ${errCount} 个` : ''}。`;
      await onImported(summary);
      if (errCount === 0 && skipCount === 0 && warnCount === 0) {
        setFiles([]);
        onClose();
      } else {
        setFeedback({ kind: errCount ? 'error' : 'info', text: summary });
      }
    } else if (skipCount > 0 && errCount === 0) {
      setFeedback({ kind: 'info', text: `本次 ${skipCount} 个文件均被过滤跳过，请查看列表原因或切换处理模式。` });
    } else {
      setFeedback({ kind: 'error', text: `上传失败（${errCount} 个），请检查后重试。` });
    }
  };

  const handlePasteSubmit = async () => {
    if (!projectId) {
      setFeedback({ kind: 'error', text: '请先选择目标知识库' });
      return;
    }
    if (!content.trim()) {
      setFeedback({ kind: 'error', text: '请填写正文内容' });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      const res = await apiJson<Record<string, unknown>>('/api/v1/workspace/ingest', token, {
        method: 'POST',
        body: JSON.stringify({
          project_id: projectId,
          title: title.trim() || null,
          content,
          ingest_mode: mode,
          ticket_status: 'done',
        }),
      });
      if (res.status === 'discarded') {
        setFeedback({
          kind: 'info',
          text: `未入库：${formatReason(res.reason) || '内容未通过质量门禁'}`,
        });
        return;
      }
      const savedTitle = String(res.title ?? title.trim());
      setTitle('');
      setContent('');
      const summary = `已入库「${savedTitle}」（${formatIngestMode(String(res.resolved_mode ?? mode))}模式）。`;
      await onImported(summary);
      onClose();
    } catch (err) {
      setFeedback({
        kind: 'error',
        text: `入库失败：${err instanceof Error ? err.message : String(err)}`,
      });
    } finally {
      setBusy(false);
    }
  };

  const pendingUploadCount = files.filter((f) => f.status === 'pending' || f.status === 'error').length;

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
        aria-labelledby="import-knowledge-title"
        className="flex max-h-[88vh] w-full max-w-2xl flex-col rounded-2xl border border-slate-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 头部 */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div>
            <h2 id="import-knowledge-title" className="text-sm font-semibold text-slate-900">
              导入知识
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              支持拖拽上传文档或直接粘贴内容，系统将自动脱敏并建立语义索引。
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭导入弹窗"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 主体 */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {/* 共用目标知识库 */}
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">目标知识库</label>
            <select
              aria-label="目标知识库"
              value={projectId}
              disabled={busy}
              onChange={(e) => {
                setProjectId(e.target.value);
                setFeedback(null);
              }}
              className="h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900"
            >
              <option value="">请选择可写知识库</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            {projectError && (
              <p role="alert" className="mt-1 text-xs text-rose-700">
                可写知识库加载失败，请刷新重试。
              </p>
            )}
            {!projectError && projects.length === 0 && (
              <p className="mt-1 text-xs text-amber-700">
                当前暂无可写入的知识库，请联系空间管理员授予编辑权限。
              </p>
            )}
          </div>

          {/* 方式切换 Tab */}
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-1">
            <button
              type="button"
              onClick={() => {
                setTab('upload');
                setFeedback(null);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                tab === 'upload'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <UploadCloud className="h-3.5 w-3.5" />
              上传文件
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('paste');
                setFeedback(null);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                tab === 'paste'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <FileText className="h-3.5 w-3.5" />
              粘贴文本
            </button>
          </div>

          {tab === 'upload' ? (
            <div className="space-y-3">
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  appendFiles(e.dataTransfer.files);
                }}
                onClick={() => fileInputRef.current?.click()}
                className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition ${
                  dragging
                    ? 'border-indigo-500 bg-indigo-50/60'
                    : 'border-slate-300 bg-slate-50/60 hover:border-indigo-400 hover:bg-indigo-50/30'
                }`}
              >
                <UploadCloud className="h-8 w-8 text-indigo-500" />
                <p className="mt-2 text-xs font-medium text-slate-800">
                  拖拽文件到这里，或点击选择文件
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  支持 Markdown、TXT、CSV、JSON、HTML、PDF（文字层）、DOCX（单文件 ≤ 10 MB，可多选）
                </p>
                <p className="mt-1 text-[11px] text-slate-400">
                  扫描件 PDF 与图片暂未启用 OCR 解析组件，上传疑似扫描 PDF 时会自动检测并提示。
                </p>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  accept={SUPPORTED_EXTS.join(',')}
                  className="hidden"
                  onChange={(e) => {
                    if (e.target.files) appendFiles(e.target.files);
                    e.target.value = '';
                  }}
                />
              </div>

              {files.length > 0 && (
                <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
                  {files.map((item) => (
                    <li key={item.id} className="flex items-center justify-between gap-3 px-3 py-2 text-xs">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate font-medium text-slate-800">{item.file.name}</span>
                          <span className="shrink-0 text-[11px] text-slate-400">
                            {formatBytes(item.file.size)}
                          </span>
                        </div>
                        {item.message && (
                          <p
                            className={`mt-0.5 truncate text-[11px] ${
                              item.status === 'error'
                                ? 'text-rose-600'
                                : item.status === 'discarded'
                                  ? 'text-amber-600'
                                  : 'text-emerald-600'
                            }`}
                            title={item.message}
                          >
                            {item.message}
                          </p>
                        )}
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="text-[11px] text-slate-500">
                          {item.status === 'pending' && '待上传'}
                          {item.status === 'uploading' && '上传中…'}
                          {item.status === 'done' && '已完成'}
                          {item.status === 'discarded' && '已跳过'}
                          {item.status === 'error' && '失败'}
                        </span>
                        <button
                          type="button"
                          aria-label={`移除 ${item.file.name}`}
                          disabled={busy}
                          onClick={() => setFiles((prev) => prev.filter((f) => f.id !== item.id))}
                          className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-rose-600 disabled:opacity-40"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            <div className="space-y-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  标题 <span className="font-normal text-slate-400">（选填，留空将自动提取）</span>
                </label>
                <input
                  value={title}
                  disabled={busy}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="留空时优先取首行标题，例如：数据库连接超时排障指南"
                  className="h-9 w-full rounded-lg border border-slate-300 px-3 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">正文内容</label>
                <textarea
                  rows={8}
                  value={content}
                  disabled={busy}
                  onChange={(e) => setContent(e.target.value)}
                  placeholder="粘贴文档、工单排障记录或 Markdown 内容（手机号/邮箱/密钥将自动脱敏）…"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>
          )}

          {/* 折叠高级选项 */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/50">
            <button
              type="button"
              onClick={() => setShowAdvanced((prev) => !prev)}
              className="flex w-full items-center justify-between px-3 py-2 text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              <span>高级选项（当前处理模式：{formatIngestMode(mode)}）</span>
              {showAdvanced ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
            </button>
            {showAdvanced && (
              <div className="border-t border-slate-200 px-3 py-3 space-y-2">
                <label className="block text-xs font-medium text-slate-700">处理模式</label>
                <select
                  value={mode}
                  disabled={busy}
                  onChange={(e) => setMode(e.target.value as IngestMode)}
                  className="h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900"
                >
                  <option value="auto">自动识别（推荐：按结构判断原文保留或提炼）</option>
                  <option value="raw">原文保留（适合制度、SOP、手册及普通笔记）</option>
                  <option value="distill">智能提炼（仅保留含排查/结论关键词的工单或对话）</option>
                </select>
                <p className="text-[11px] text-slate-500">
                  「智能提炼」会过滤过短、寒暄或不含结论关键词的内容；普通文档建议使用默认的「自动识别」。
                </p>
              </div>
            )}
          </div>

          {feedback && (
            <p
              role={feedback.kind === 'error' ? 'alert' : 'status'}
              className={`rounded-lg border px-3 py-2 text-xs ${
                feedback.kind === 'error'
                  ? 'border-rose-200 bg-rose-50 text-rose-700'
                  : feedback.kind === 'success'
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                    : 'border-amber-200 bg-amber-50 text-amber-800'
              }`}
            >
              {feedback.text}
            </p>
          )}
        </div>

        {/* 底部 */}
        <div className="flex items-center justify-between gap-3 border-t border-slate-100 px-5 py-3">
          <span className="text-[11px] text-slate-400">
            {draftRestored ? '草稿已自动保存，刷新或切页不会丢失' : '内容仅保存于当前标签页会话'}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
            >
              取消
            </button>
            {tab === 'upload' ? (
              <button
                type="button"
                disabled={busy || !projectId || pendingUploadCount === 0}
                onClick={() => void handleUploadAll()}
                className="h-8 rounded-lg bg-indigo-600 px-4 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {busy ? '上传中…' : `开始上传（${pendingUploadCount}）`}
              </button>
            ) : (
              <button
                type="button"
                disabled={busy || !projectId || !content.trim()}
                onClick={() => void handlePasteSubmit()}
                className="h-8 rounded-lg bg-indigo-600 px-4 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {busy ? '入库中…' : '确认入库'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
