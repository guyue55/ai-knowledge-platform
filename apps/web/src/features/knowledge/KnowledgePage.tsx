import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, Plus, Search, Trash2, Upload, X } from 'lucide-react';
import { WorkspaceProjectManager } from './WorkspaceProjectManager';
import { WorkspaceDocumentLink } from '../../components/ui/WorkspaceDocumentLink';
import { apiJson, type DocumentItem, type ProjectItem } from '../../api/client';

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
  const [searchQ, setSearchQ] = useState('');
  const [filterProjectId, setFilterProjectId] = useState('');
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [movingDocId, setMovingDocId] = useState<string | null>(null);
  const [moveTargetProjectId, setMoveTargetProjectId] = useState('');
  const [moveBusy, setMoveBusy] = useState(false);

  const loadData = async (q = searchQ, projFilter = filterProjectId) => {
    if (!token) return;
    setLoadingDocs(true);
    setListError(false);
    try {
      const qs = new URLSearchParams({ q, limit: '30' });
      if (projFilter) qs.set('project_id', projFilter);
      const res = await apiJson<{ documents: DocumentItem[] }>(
        `/api/v1/workspace/documents?${qs.toString()}`, token
      );
      setDocs(res.documents);
    } catch {
      setListError(true);
      setDocs([]);
    } finally {
      setLoadingDocs(false);
    }
  };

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
    try {
      await apiJson(`/api/v1/workspace/documents/${encodeURIComponent(docId)}/move`, token, {
        method: 'PUT',
        body: JSON.stringify({ target_project_id: moveTargetProjectId }),
      });
      setMovingDocId(null);
      setMoveTargetProjectId('');
      setIngestBanner('已移动文档并同步更新访问权限。');
      await loadData(searchQ);
    } catch (err) {
      setIngestBanner(err instanceof Error ? err.message : '移动失败，请稍后重试。');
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
      {/* 2. 已授权文档管理表 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <FileText className="h-4 w-4 text-indigo-600" />
            已授权知识库文档（{docs.length}）
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void loadData(searchQ, filterProjectId);
            }}
            className="flex flex-wrap gap-2"
          >
            <select
              aria-label="按知识库筛选文档"
              value={filterProjectId}
              onChange={(e) => {
                const next = e.target.value;
                setFilterProjectId(next);
                void loadData(searchQ, next);
              }}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-700"
            >
              <option value="">全部知识库</option>
              {visibleProjects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
              <input
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="按标题过滤…"
                className="rounded-lg border border-slate-300 pl-8 pr-3 py-1.5 text-xs"
              />
            </div>
            <button
              type="submit"
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium hover:bg-slate-50"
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
            <table className="w-full text-left text-xs">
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
                        className="block max-w-md truncate font-medium text-slate-800 hover:underline">{d.title}</WorkspaceDocumentLink>
                      <div className="font-mono text-[11px] text-slate-400">{d.id}</div>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          d.authority_tier === 'official'
                            ? 'bg-indigo-50 text-indigo-700'
                            : d.authority_tier === 'curated'
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {d.authority_tier}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-slate-500">
                      {d.source_system} · {d.ingest_mode}
                    </td>
                    <td className="py-2.5 pl-3 text-right">
                      {movingDocId === d.id ? (
                        <div className="inline-flex items-center gap-1">
                          <select
                            aria-label="选择目标知识库"
                            value={moveTargetProjectId}
                            disabled={moveBusy}
                            onChange={(e) => setMoveTargetProjectId(e.target.value)}
                            className="max-w-[140px] rounded-md border border-slate-300 bg-white px-2 py-1 text-[11px]"
                          >
                            <option value="">选择知识库</option>
                            {projects
                              .filter((p) => p.id !== d.project_id)
                              .map((p) => (
                                <option key={p.id} value={p.id}>
                                  {p.name}
                                </option>
                              ))}
                          </select>
                          <button
                            type="button"
                            disabled={moveBusy || !moveTargetProjectId}
                            onClick={() => void handleMove(d.id)}
                            className="rounded-md bg-indigo-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                          >
                            确定
                          </button>
                          <button
                            type="button"
                            disabled={moveBusy}
                            onClick={() => {
                              setMovingDocId(null);
                              setMoveTargetProjectId('');
                            }}
                            className="rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                          >
                            取消
                          </button>
                        </div>
                      ) : confirmDeleteId === d.id ? (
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
      </section>
    </div>
  );
}
