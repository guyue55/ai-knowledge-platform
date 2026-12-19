import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, Plus, Search, Trash2, Upload, X } from 'lucide-react';
import { WorkspaceProjectManager } from './WorkspaceProjectManager';
import { WorkspaceDocumentLink } from '../../components/ui/WorkspaceDocumentLink';
import { apiJson, type DocumentItem, type ProjectItem } from '../../api/client';
import {
  formatAuthorityTier,
  formatIngestMode,
  formatJobStatus,
  formatSourceSystem,
} from '../../api/documentLabels';

export function KnowledgePage({
  token,
  userScope,
  canManageProjects,
  draft,
  onClearDraft,
  onOpenDocument,
}: {
  token: string | undefined;
  userScope?: string;
  canManageProjects?: boolean;
  draft?: { title: string; content: string } | null;
  onClearDraft?: () => void;
  onOpenDocument: (id: string) => void;
}) {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [visibleProjects, setVisibleProjects] = useState<ProjectItem[]>([]);
  const [projectId, setProjectId] = useState('');
  const [projectError, setProjectError] = useState(false);
  const [listError, setListError] = useState(false);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [mode, setMode] = useState<'distill' | 'raw' | 'auto'>('distill');
  const [showIngest, setShowIngest] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [ingestBanner, setIngestBanner] = useState<string | null>(null);

  useEffect(() => {
    if (draft) {
      setTitle(draft.title);
      setContent(draft.content);
      setMode('raw');
      setShowIngest(true);
      setIngestBanner('已从 AI 问答台带入草稿，确认后点击「提交沉淀入库」即可入库');
      onClearDraft?.();
    }
  }, [draft]);

  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [docTotal, setDocTotal] = useState(0);
  const [docOffset, setDocOffset] = useState(0);
  const DOC_PAGE_SIZE = 20;
  const [searchQ, setSearchQ] = useState('');
  const [filterProjectId, setFilterProjectId] = useState('');
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [movingDocId, setMovingDocId] = useState<string | null>(null);
  const [moveTargetProjectId, setMoveTargetProjectId] = useState('');
  const [moveBusy, setMoveBusy] = useState(false);
  const [moveError, setMoveError] = useState('');
  const [moveBanner, setMoveBanner] = useState('');

  useEffect(() => {
    if (!movingDocId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !moveBusy) {
        setMovingDocId(null);
        setMoveTargetProjectId('');
        setMoveError('');
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [movingDocId, moveBusy]);
  const [listMode, setListMode] = useState<'docs' | 'jobs'>('docs');
  const [jobs, setJobs] = useState<{
    id: string; source_system: string; external_id: string; generation: number;
    status: string; error_message: string | null; created_at: string | null;
  }[]>([]);
  const [jobsTotal, setJobsTotal] = useState(0);
  const [jobsOffset, setJobsOffset] = useState(0);
  const [jobsStatus, setJobsStatus] = useState('');
  const [loadingJobs, setLoadingJobs] = useState(false);

  const loadData = async (q = searchQ, projFilter = filterProjectId, off = docOffset) => {
    if (!token) return;
    setLoadingDocs(true);
    setListError(false);
    try {
      const qs = new URLSearchParams({ q, limit: String(DOC_PAGE_SIZE), offset: String(off) });
      if (projFilter) qs.set('project_id', projFilter);
      const res = await apiJson<{ documents: DocumentItem[]; total?: number }>(
        `/api/v1/workspace/documents?${qs.toString()}`, token
      );
      const totalCount = typeof res.total === 'number' ? res.total : res.documents.length;
      if (off > 0 && res.documents.length === 0 && totalCount > 0) {
        const lastValidOffset = Math.max(0, Math.floor((totalCount - 1) / DOC_PAGE_SIZE) * DOC_PAGE_SIZE);
        await loadData(q, projFilter, lastValidOffset);
        return;
      }
      setDocs(res.documents);
      setDocTotal(totalCount);
      setDocOffset(off);
    } catch {
      setListError(true);
      setDocs([]);
      setDocTotal(0);
    } finally {
      setLoadingDocs(false);
    }
  };

  const loadJobs = useCallback(async (st = jobsStatus, off = jobsOffset) => {
    if (!token || !canManageProjects) return;
    setLoadingJobs(true);
    try {
      const qs = new URLSearchParams({ limit: '20', offset: String(off) });
      if (st) qs.set('status_filter', st);
      const res = await apiJson<{
        total: number;
        items: {
          id: string; source_system: string; external_id: string; generation: number;
          status: string; error_message: string | null; created_at: string | null;
        }[];
      }>(`/api/v1/workspace/ingest-jobs?${qs.toString()}`, token);
      setJobs(res.items);
      setJobsTotal(res.total);
      setJobsOffset(off);
    } catch {
      setJobs([]);
      setJobsTotal(0);
    } finally {
      setLoadingJobs(false);
    }
  }, [token, canManageProjects, jobsStatus, jobsOffset]);

  useEffect(() => {
    if (listMode === 'jobs') void loadJobs(jobsStatus, jobsOffset);
  }, [listMode, jobsStatus, jobsOffset, loadJobs]);

  const writableRequest = useRef<AbortController | null>(null);
  const loadWritableProjects = useCallback(() => {
    if (!token) return;
    writableRequest.current?.abort();
    const controller = new AbortController();
    writableRequest.current = controller;
    setProjectError(false);
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/writable-projects', token, {
      signal: controller.signal,
    }).then(({ projects: writable }) => {
      if (controller.signal.aborted) return;
      setProjects(writable);
      setProjectId((current) => writable.some((item) => item.id === current) ? current : '');
    }).catch(() => {
      if (!controller.signal.aborted) setProjectError(true);
    });
  }, [token]);

  useEffect(() => {
    if (!token) return;
    setProjects([]);
    setVisibleProjects([]);
    setProjectId('');
    setFilterProjectId('');
    loadWritableProjects();
    const controller = new AbortController();
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/projects', token, {
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) setVisibleProjects(res.projects);
      })
      .catch(() => {
        if (!controller.signal.aborted) setVisibleProjects([]);
      });
    void loadData('');
    return () => {
      writableRequest.current?.abort();
      controller.abort();
    };
  }, [token, loadWritableProjects]);

  const handleFileLoad = async (file: File | undefined) => {
    if (!file) return;
    const lower = file.name.toLowerCase();
    if (lower.endsWith('.md') || lower.endsWith('.txt') || lower.endsWith('.markdown')) {
      const text = await file.text();
      setTitle((prev) => prev || file.name.replace(/\.[^.]+$/, ''));
      setContent(text.slice(0, 20000));
      if (lower.endsWith('.md') || lower.endsWith('.markdown')) setMode('raw');
      return;
    }
    if (!projectId) {
      setIngestBanner('请先选择目标知识库后再上传文件');
      return;
    }
    setSubmitting(true);
    setIngestBanner(null);
    try {
      const form = new FormData();
      form.append('project_id', projectId);
      form.append('ingest_mode', mode);
      form.append('file', file);
      const res = await fetch('/api/v1/workspace/ingest-file', {
        method: 'POST',
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: form,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
      const data = (await res.json()) as Record<string, unknown>;
      setIngestBanner(
        `文件解析入库完成：${String(data.filename)} · 状态=${String(data.status)} · 文档=${String(data.document_id)}`
      );
      await loadData(searchQ);
    } catch (err) {
      setIngestBanner(`文件上传失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleIngest = async () => {
    if (!projectId || !title.trim() || !content.trim()) return;
    setSubmitting(true);
    setIngestBanner(null);
    try {
      const res = await apiJson<Record<string, unknown>>('/api/v1/workspace/ingest', token, {
        method: 'POST',
        body: JSON.stringify({
          project_id: projectId,
          title: title.trim(),
          content,
          ingest_mode: mode,
          ticket_status: 'done',
        }),
      });
      setIngestBanner(
        `入库完成：状态=${String(res.status)} · 模式=${String(res.resolved_mode)} · 文档=${String(res.document_id)}`
      );
      setTitle('');
      setContent('');
      await loadData(searchQ);
    } catch (err) {
      setIngestBanner(`入库失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (docId: string) => {
    await apiJson(`/api/v1/workspace/documents/${docId}`, token, { method: 'DELETE' });
    setConfirmDeleteId(null);
    await loadData(searchQ);
  };

  const handleMove = async (docId: string) => {
    if (!token || !moveTargetProjectId) return;
    setMoveBusy(true);
    setMoveError('');
    try {
      await apiJson(`/api/v1/workspace/documents/${encodeURIComponent(docId)}/move`, token, {
        method: 'PUT',
        body: JSON.stringify({ target_project_id: moveTargetProjectId }),
      });
      setMovingDocId(null);
      setMoveTargetProjectId('');
      setMoveBanner('已移动文档并同步更新访问权限。');
      await loadData(searchQ);
    } catch (err) {
      setMoveError(err instanceof Error ? err.message : '移动失败，请稍后重试。');
    } finally {
      setMoveBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      {token && userScope && canManageProjects && <WorkspaceProjectManager token={token} scope={userScope} projects={projects}
        onChanged={(updated) => {
          // 取消变更前发出的读请求，只允许变更后的列表确认覆盖当前状态。
          loadWritableProjects();
          setProjects((current) => current.some((project) => project.id === updated.id)
            ? current.map((project) => project.id === updated.id ? updated : project)
            : [updated, ...current]);
        }}
        onDeleted={(deletedId) => {
          loadWritableProjects();
          setProjects((current) => current.filter((project) => project.id !== deletedId));
          setVisibleProjects((current) => current.filter((project) => project.id !== deletedId));
          if (filterProjectId === deletedId) setFilterProjectId('');
          if (projectId === deletedId) setProjectId('');
        }} />}
      {/* 1. 可折叠知识导入面板（默认收起，释放首屏给空间卡片与文档表） */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold text-slate-900">文档与资料</h1>
          <p className="mt-0.5 text-xs text-slate-500">
            按知识库浏览、筛选、导入或整理文档，上传后自动脱敏并建立语义索引。
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowIngest((prev) => !prev)}
          className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium shadow-xs transition ${
            showIngest
              ? 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
              : 'bg-indigo-600 text-white hover:bg-indigo-700'
          }`}
        >
          {showIngest ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
          {showIngest ? '收起导入表单' : '导入知识'}
        </button>
      </div>
      {showIngest && (
      <section className="rounded-2xl border border-indigo-100 bg-white p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">导入文档或提炼工单</h2>
            <p className="text-xs text-slate-500">
              支持上传 Markdown、纯文本、PDF 或 Word 文件，自动脱敏并整理入库
            </p>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100">
            <Upload className="h-3.5 w-3.5" />
            导入 .md / .txt / .pdf / .docx
            <input
              type="file"
              accept=".md,.txt,.markdown,.pdf,.docx,.html,.csv"
              className="hidden"
              onChange={(e) => void handleFileLoad(e.target.files?.[0])}
            />
          </label>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">目标知识库</label>
            <select
              aria-label="目标知识库"
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">请选择可写知识库</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select>
            {projectError && <p role="alert" className="mt-1 text-xs text-rose-700">可写知识库加载失败，请刷新重试。</p>}
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">文档 / 工单标题</label>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="例如：数据库连接超时排障指南"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">处理模式</label>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as 'distill' | 'raw' | 'auto')}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="distill">智能提炼（工单/对话自动脱敏）</option>
              <option value="raw">原文保留（制度/SOP/手册）</option>
              <option value="auto">自动识别</option>
            </select>
          </div>
        </div>

        <textarea
          rows={4}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="粘贴工单排障过程或正式 Markdown 文档（手机号/邮箱/密钥将自动脱敏）…"
          className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none"
        />

        <div className="flex items-center justify-between gap-3">
          <button
            type="button"
            disabled={submitting || !projectId || !title.trim() || !content.trim()}
            onClick={() => void handleIngest()}
            className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {submitting ? '正在脱敏并索引…' : '提交沉淀入库'}
          </button>
          {ingestBanner && (
            <div className="flex-1 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              {ingestBanner}
            </div>
          )}
        </div>
      </section>
      )}

      {listError && <p role="alert" className="text-sm text-rose-700">文档加载失败，请重新筛选。</p>}
      {moveBanner && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          <span>{moveBanner}</span>
          <button
            type="button"
            aria-label="关闭提示"
            onClick={() => setMoveBanner('')}
            className="rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      {/* 2. 已授权文档管理表 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <FileText className="h-4 w-4 text-indigo-600" />
            已授权知识库文档（{docTotal}）
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void loadData(searchQ, filterProjectId, 0);
            }}
            className="flex flex-wrap gap-2"
          >
            <select
              aria-label="按知识库筛选文档"
              value={filterProjectId}
              onChange={(e) => {
                const next = e.target.value;
                setFilterProjectId(next);
                void loadData(searchQ, next, 0);
              }}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-700"
            >
              <option value="">全部知识库</option>
              {visibleProjects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="按标题过滤…"
                className="h-8 rounded-lg border border-slate-300 pl-8 pr-3 text-xs"
              />
            </div>
            <button
              type="submit"
              className="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium hover:bg-slate-50"
            >
              筛选
            </button>
          </form>
        </div>

        {loadingDocs ? (
          <div className="py-8 text-center text-xs text-slate-400">正在加载文档…</div>
        ) : docs.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-xs text-slate-400">
            暂无有权查看的文档
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full table-fixed text-left text-xs">
              <colgroup>
                <col />
                <col className="w-28" />
                <col className="w-48" />
                <col className="w-[152px]" />
              </colgroup>
              <thead>
                <tr className="border-b border-slate-100 text-slate-500">
                  <th className="py-2 pr-3 font-medium">标题</th>
                  <th className="py-2 px-3 font-medium">权威层级</th>
                  <th className="py-2 px-3 font-medium">来源 / 模式</th>
                  <th className="py-2 pl-3 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {docs.map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50/70">
                    <td className="py-2.5 pr-3">
                      <WorkspaceDocumentLink documentId={d.id} onOpen={onOpenDocument}
                        className="block truncate font-medium text-slate-800 hover:underline">{d.title}</WorkspaceDocumentLink>
                      <div className="truncate font-mono text-[11px] text-slate-400">{d.id}</div>
                    </td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          d.authority_tier === 'official'
                            ? 'bg-indigo-50 text-indigo-700'
                            : d.authority_tier === 'curated'
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {formatAuthorityTier(d.authority_tier)}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 whitespace-nowrap text-slate-500 truncate" title={`${d.source_system} · ${d.ingest_mode}`}>
                      {formatSourceSystem(d.source_system)} · {formatIngestMode(d.ingest_mode)}
                    </td>
                    <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                      {confirmDeleteId === d.id ? (
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => void handleDelete(d.id)}
                            className="rounded-md bg-rose-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-rose-700"
                          >
                            确认删除
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                          >
                            取消
                          </button>
                        </div>
                      ) : (
                        <div className="inline-flex items-center gap-1">
                          {projects.length > 1 && (
                            <button
                              type="button"
                              onClick={() => {
                                setMovingDocId(d.id);
                                setMoveTargetProjectId('');
                                setMoveError('');
                              }}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                            >
                              移动
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(d.id)}
                            className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2 py-1 text-[11px] text-rose-600 hover:bg-rose-50"
                          >
                            <Trash2 className="h-3 w-3" />
                            删除
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {docTotal > DOC_PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-500">
            <span>
              第 {Math.floor(docOffset / DOC_PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(docTotal / DOC_PAGE_SIZE))} 页 · 共 {docTotal} 篇
            </span>
            <div className="inline-flex items-center gap-1.5">
              <button
                type="button"
                disabled={loadingDocs || docOffset === 0}
                onClick={() => void loadData(searchQ, filterProjectId, Math.max(0, docOffset - DOC_PAGE_SIZE))}
                className="rounded-lg border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
              >
                上一页
              </button>
              <button
                type="button"
                disabled={loadingDocs || docOffset + DOC_PAGE_SIZE >= docTotal}
                onClick={() => void loadData(searchQ, filterProjectId, docOffset + DOC_PAGE_SIZE)}
                className="rounded-lg border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </div>
        )}
      </section>

      {canManageProjects && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-slate-900">入库同步任务</h2>
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                {listMode === 'jobs' ? `共 ${jobsTotal} 条` : '管理员可见'}
              </span>
            </div>
            <div className="flex items-center gap-2">
              {listMode === 'jobs' && (
                <select
                  aria-label="筛选任务状态"
                  value={jobsStatus}
                  onChange={(e) => {
                    setJobsStatus(e.target.value);
                    setJobsOffset(0);
                  }}
                  className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs"
                >
                  <option value="">全部状态</option>
                  <option value="queued">排队中</option>
                  <option value="processing">处理中</option>
                  <option value="indexed">已完成</option>
                  <option value="failed">失败</option>
                </select>
              )}
              <button
                type="button"
                onClick={() => {
                  if (listMode === 'jobs') {
                    setListMode('docs');
                  } else {
                    setListMode('jobs');
                    void loadJobs(jobsStatus, 0);
                  }
                }}
                className="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {listMode === 'jobs' ? '收起记录' : '查看入库记录'}
              </button>
            </div>
          </div>
          {listMode === 'jobs' && (
            loadingJobs ? (
              <div className="py-6 text-center text-xs text-slate-400">正在加载入库记录…</div>
            ) : jobs.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 py-6 text-center text-xs text-slate-400">
                暂无匹配的入库任务记录
              </div>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-100 text-slate-500">
                        <th className="py-2 pr-3 font-medium">任务 ID</th>
                        <th className="py-2 px-3 font-medium">来源 / 外部 ID</th>
                        <th className="py-2 px-3 font-medium">状态</th>
                        <th className="py-2 px-3 font-medium">错误信息</th>
                        <th className="py-2 pl-3 text-right font-medium">时间</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {jobs.map((j) => (
                        <tr key={j.id}>
                          <td className="py-2 pr-3 font-mono text-[11px] text-slate-600">{j.id}</td>
                          <td className="py-2 px-3 font-mono text-[11px] text-slate-500">{j.source_system}:{j.external_id}</td>
                          <td className="py-2 px-3">
                            <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                              j.status === 'indexed' ? 'bg-emerald-50 text-emerald-700'
                                : j.status === 'failed' ? 'bg-rose-50 text-rose-700'
                                  : 'bg-amber-50 text-amber-700'
                            }`}>{formatJobStatus(j.status)}</span>
                          </td>
                          <td className="py-2 px-3 max-w-xs truncate text-rose-600" title={j.error_message ?? ''}>
                            {j.error_message || '—'}
                          </td>
                          <td className="py-2 pl-3 text-right font-mono text-[11px] text-slate-400">
                            {j.created_at ? j.created_at.replace('T', ' ').slice(0, 19) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {jobsTotal > 20 && (
                  <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-500">
                    <span>第 {Math.floor(jobsOffset / 20) + 1} / {Math.max(1, Math.ceil(jobsTotal / 20))} 页 · 共 {jobsTotal} 条</span>
                    <div className="inline-flex items-center gap-1.5">
                      <button type="button" disabled={jobsOffset === 0} onClick={() => setJobsOffset(Math.max(0, jobsOffset - 20))}
                        className="rounded-lg border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40">上一页</button>
                      <button type="button" disabled={jobsOffset + 20 >= jobsTotal} onClick={() => setJobsOffset(jobsOffset + 20)}
                        className="rounded-lg border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40">下一页</button>
                    </div>
                  </div>
                )}
              </>
            )
          )}
        </section>
      )}

      {movingDocId && (() => {
        const doc = docs.find((item) => item.id === movingDocId);
        if (!doc) return null;
        const currentProj = projects.find((p) => p.id === doc.project_id) ?? visibleProjects.find((p) => p.id === doc.project_id);
        const closeMove = () => {
          if (moveBusy) return;
          setMovingDocId(null);
          setMoveTargetProjectId('');
          setMoveError('');
        };
        return (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
            onClick={closeMove}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="move-doc-title"
              className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-xl space-y-4"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 id="move-doc-title" className="text-sm font-semibold text-slate-900">
                    移动文档到其他知识库
                  </h3>
                  <p className="mt-1 truncate text-xs text-slate-500" title={doc.title}>
                    {doc.title}
                  </p>
                </div>
                <button
                  type="button"
                  aria-label="关闭移动弹窗"
                  disabled={moveBusy}
                  onClick={closeMove}
                  className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 disabled:opacity-50"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="space-y-3">
                <div className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
                  当前所属知识库：<span className="font-medium text-slate-900">{currentProj?.name ?? doc.project_id}</span>
                </div>
                <label className="grid gap-1.5 text-xs font-medium text-slate-700">
                  目标知识库
                  <select
                    aria-label="选择目标知识库"
                    value={moveTargetProjectId}
                    disabled={moveBusy}
                    onChange={(e) => {
                      setMoveTargetProjectId(e.target.value);
                      setMoveError('');
                    }}
                    className="h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs font-normal text-slate-900"
                  >
                    <option value="">请选择目标知识库</option>
                    {projects
                      .filter((p) => p.id !== doc.project_id)
                      .map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                  </select>
                </label>
                {moveError && (
                  <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                    {moveError}
                  </p>
                )}
              </div>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  disabled={moveBusy}
                  onClick={closeMove}
                  className="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={moveBusy || !moveTargetProjectId}
                  onClick={() => void handleMove(doc.id)}
                  className="h-8 rounded-lg bg-indigo-600 px-3.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {moveBusy ? '移动中…' : '确认移动'}
                </button>
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
