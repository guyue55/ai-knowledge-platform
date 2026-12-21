import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Download,
  FileText,
  FolderLock,
  FolderOpen,
  Layers,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { KnowledgeImportModal } from '../../components/knowledge/KnowledgeImportModal';
import { useConfirm } from '../../components/ui/ConfirmDialog';
import { TablePagination } from '../../components/ui/TablePagination';
import { WorkspaceDocumentLink } from '../../components/ui/WorkspaceDocumentLink';
import { apiJson, fetchWithAuth, type DocumentItem, type FolderItem, type ProjectItem } from '../../api/client';
import {
  formatAuthorityTier,
  formatIngestMode,
  formatJobStatus,
  formatSourceSystem,
} from '../../api/documentLabels';
import { ProjectEditorModal } from './ProjectEditorModal';
import { WorkspaceFolderTree } from './WorkspaceFolderTree';
import { readProjectCreation } from './projectCreationState';

function readInitialParam(key: string): string {
  try {
    return new URLSearchParams(window.location.search).get(key) || '';
  } catch {
    return '';
  }
}

function syncKnowledgeUrl(projectId: string, folderId: string) {
  try {
    const url = new URL(window.location.href);
    if (projectId) url.searchParams.set('project', projectId);
    else url.searchParams.delete('project');
    if (projectId && folderId) url.searchParams.set('folder', folderId);
    else url.searchParams.delete('folder');
    window.history.replaceState({}, '', url.toString());
  } catch {
    // 忽略异常环境
  }
}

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
  const [showIngest, setShowIngest] = useState(false);

  const [projectModal, setProjectModal] = useState<{
    open: boolean;
    mode: 'create' | 'edit';
    project?: ProjectItem | null;
  }>({ open: false, mode: 'create', project: null });
  const [hasPendingCreate, setHasPendingCreate] = useState(false);
  const [projectBusy, setProjectBusy] = useState(false);

  useEffect(() => {
    if (userScope) {
      setHasPendingCreate(Boolean(readProjectCreation(window.sessionStorage, userScope)));
    }
  }, [userScope, projectModal.open]);

  useEffect(() => {
    if (draft) setShowIngest(true);
  }, [draft]);

  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [docTotal, setDocTotal] = useState(0);
  const [docOffset, setDocOffset] = useState(0);
  const [docPageSize, setDocPageSize] = useState(20);
  const docsScrollRef = useRef<HTMLDivElement | null>(null);
  const [searchQ, setSearchQ] = useState('');
  const [filterProjectId, setFilterProjectId] = useState(() => readInitialParam('project'));
  const [filterFolderId, setFilterFolderId] = useState(() => readInitialParam('folder'));
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [movingDocId, setMovingDocId] = useState<string | null>(null);
  const [moveTargetProjectId, setMoveTargetProjectId] = useState('');
  const [moveTargetFolderId, setMoveTargetFolderId] = useState('');
  const [moveFolders, setMoveFolders] = useState<FolderItem[]>([]);
  const [moveBusy, setMoveBusy] = useState(false);
  const [moveError, setMoveError] = useState('');
  const [noticeBanner, setNoticeBanner] = useState<{ text: string; error?: boolean } | null>(null);
  const confirm = useConfirm();
  const [exportingSkill, setExportingSkill] = useState(false);

  useEffect(() => {
    if (!movingDocId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !moveBusy) {
        setMovingDocId(null);
        setMoveTargetProjectId('');
        setMoveTargetFolderId('');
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
    document_id?: string | null; document_title?: string | null;
    project_id?: string | null; project_name?: string | null;
  }[]>([]);
  const [jobsTotal, setJobsTotal] = useState(0);
  const [jobsBadgeTotal, setJobsBadgeTotal] = useState(0);
  const [jobsOffset, setJobsOffset] = useState(0);
  const [jobsPageSize, setJobsPageSize] = useState(20);
  const [jobsStatus, setJobsStatus] = useState('');
  const [loadingJobs, setLoadingJobs] = useState(false);
  const jobsScrollRef = useRef<HTMLDivElement | null>(null);
  const jobsRequest = useRef<AbortController | null>(null);

  const foldersCache = useRef<Record<string, FolderItem[]>>({});
  const foldersRequest = useRef<AbortController | null>(null);
  const loadFolders = useCallback(async (pid: string) => {
    foldersRequest.current?.abort();
    if (!token || !pid) {
      setFolders([]);
      return;
    }
    const controller = new AbortController();
    foldersRequest.current = controller;
    try {
      const res = await apiJson<{ folders: FolderItem[] }>(
        `/api/v1/workspace/projects/${encodeURIComponent(pid)}/folders`,
        token,
        { signal: controller.signal },
      );
      if (controller.signal.aborted) return;
      foldersCache.current[pid] = res.folders;
      setFolders(res.folders);
    } catch {
      if (!controller.signal.aborted && !(pid in foldersCache.current)) {
        setFolders([]);
      }
    }
  }, [token]);

  useEffect(() => {
    if (!token || !movingDocId || !moveTargetProjectId) {
      setMoveFolders([]);
      return;
    }
    const controller = new AbortController();
    void apiJson<{ folders: FolderItem[] }>(
      `/api/v1/workspace/projects/${encodeURIComponent(moveTargetProjectId)}/folders`,
      token,
      { signal: controller.signal },
    )
      .then((res) => {
        if (!controller.signal.aborted) setMoveFolders(res.folders);
      })
      .catch(() => {
        if (!controller.signal.aborted) setMoveFolders([]);
      });
    return () => controller.abort();
  }, [token, movingDocId, moveTargetProjectId]);

  const docsRequest = useRef<AbortController | null>(null);
  const loadData = useCallback(async (
    q: string,
    projFilter: string,
    off: number,
    fldFilter: string,
    size = docPageSize,
  ) => {
    if (!token) return;
    docsRequest.current?.abort();
    const controller = new AbortController();
    docsRequest.current = controller;
    setLoadingDocs(true);
    setListError(false);
    try {
      const qs = new URLSearchParams({ q, limit: String(size), offset: String(off) });
      if (projFilter) qs.set('project_id', projFilter);
      if (projFilter && fldFilter) qs.set('folder_id', fldFilter);
      const res = await apiJson<{ documents: DocumentItem[]; total?: number }>(
        `/api/v1/workspace/documents?${qs.toString()}`,
        token,
        { signal: controller.signal },
      );
      if (controller.signal.aborted) return;
      const totalCount = typeof res.total === 'number' ? res.total : res.documents.length;
      if (off > 0 && res.documents.length === 0 && totalCount > 0) {
        const lastValidOffset = Math.max(0, Math.floor((totalCount - 1) / size) * size);
        await loadData(q, projFilter, lastValidOffset, fldFilter, size);
        return;
      }
      setDocs(res.documents);
      setDocTotal(totalCount);
      setDocOffset(off);
      if (docsScrollRef.current) docsScrollRef.current.scrollTop = 0;
    } catch {
      if (!controller.signal.aborted) {
        setListError(true);
        setDocs([]);
        setDocTotal(0);
      }
    } finally {
      if (!controller.signal.aborted) {
        setLoadingDocs(false);
      }
    }
  }, [token, docPageSize]);

  const loadJobs = useCallback(async (st = jobsStatus, off = jobsOffset, size = jobsPageSize) => {
    if (!token || !canManageProjects) return;
    jobsRequest.current?.abort();
    const controller = new AbortController();
    jobsRequest.current = controller;
    setLoadingJobs(true);
    try {
      const qs = new URLSearchParams({ limit: String(size), offset: String(off) });
      if (st) qs.set('status_filter', st);
      const res = await apiJson<{
        total: number;
        items: {
          id: string; source_system: string; external_id: string; generation: number;
          status: string; error_message: string | null; created_at: string | null;
          document_id?: string | null; document_title?: string | null;
          project_id?: string | null; project_name?: string | null;
        }[];
      }>(`/api/v1/workspace/ingest-jobs?${qs.toString()}`, token, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setJobs(res.items);
      setJobsTotal(res.total);
      if (!st) setJobsBadgeTotal(res.total);
      setJobsOffset(off);
      if (jobsScrollRef.current) jobsScrollRef.current.scrollTop = 0;
    } catch {
      if (!controller.signal.aborted) {
        setJobs([]);
        setJobsTotal(0);
      }
    } finally {
      if (!controller.signal.aborted) {
        setLoadingJobs(false);
      }
    }
  }, [token, canManageProjects, jobsStatus, jobsOffset, jobsPageSize]);

  // 预拉取任务总数，避免首次点击 Tab 时角标突然出现导致宽度跳动
  useEffect(() => {
    if (!token || !canManageProjects) return;
    const controller = new AbortController();
    void apiJson<{ total: number }>('/api/v1/workspace/ingest-jobs?limit=1&offset=0', token, {
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) {
          setJobsTotal(res.total);
          setJobsBadgeTotal(res.total);
        }
      })
      .catch(() => {
        // 忽略预拉取失败，切到任务 Tab 时会再次请求
      });
    return () => controller.abort();
  }, [token, canManageProjects]);

  useEffect(() => {
    if (listMode === 'jobs') void loadJobs(jobsStatus, jobsOffset, jobsPageSize);
  }, [listMode, jobsStatus, jobsOffset, jobsPageSize, loadJobs]);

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

  const visibleRequest = useRef<AbortController | null>(null);
  const loadVisibleProjects = useCallback(() => {
    if (!token) return;
    visibleRequest.current?.abort();
    const controller = new AbortController();
    visibleRequest.current = controller;
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/projects', token, {
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) setVisibleProjects(res.projects);
      })
      .catch(() => {
        if (!controller.signal.aborted) setVisibleProjects([]);
      });
  }, [token]);

  useEffect(() => {
    if (!token) return;
    setProjects([]);
    setVisibleProjects([]);
    loadWritableProjects();
    loadVisibleProjects();
    const initProj = readInitialParam('project');
    const initFld = readInitialParam('folder');
    if (initProj) void loadFolders(initProj);
    void loadData('', initProj, 0, initFld);
    return () => {
      writableRequest.current?.abort();
      visibleRequest.current?.abort();
      foldersRequest.current?.abort();
      docsRequest.current?.abort();
      jobsRequest.current?.abort();
    };
  }, [token, loadWritableProjects, loadVisibleProjects, loadFolders, loadData]);

  const selectScope = (nextProjectId: string, nextFolderId = '') => {
    const projectChanged = nextProjectId !== filterProjectId;
    setFilterProjectId(nextProjectId);
    setFilterFolderId(nextFolderId);
    syncKnowledgeUrl(nextProjectId, nextFolderId);
    if (projectChanged) {
      setConfirmDeleteId(null);
      // 先切换至目标库缓存目录（或立即清空），避免短暂残留上一个库的目录树引起闪烁
      setFolders(nextProjectId ? (foldersCache.current[nextProjectId] ?? []) : []);
      void loadFolders(nextProjectId);
    }
    if (nextProjectId && projects.some((p) => p.id === nextProjectId)) {
      setProjectId(nextProjectId);
    }
    void loadData(searchQ, nextProjectId, 0, nextFolderId);
  };

  const handleDeleteProject = async (project: ProjectItem) => {
    if (!token || projectBusy) return;
    const ok = await confirm({
      title: '删除空知识库',
      description: `确认删除空知识库「${project.name}」吗？若库内仍有活跃文档，系统将拒绝删除。`,
      confirmText: '确认删除',
      tone: 'danger',
    });
    if (!ok) return;
    setProjectBusy(true);
    setNoticeBanner(null);
    try {
      await apiJson(`/api/v1/workspace/projects/${encodeURIComponent(project.id)}`, token, {
        method: 'DELETE',
      });
      loadWritableProjects();
      setProjects((cur) => cur.filter((p) => p.id !== project.id));
      setVisibleProjects((cur) => cur.filter((p) => p.id !== project.id));
      if (filterProjectId === project.id) selectScope('', '');
      if (projectId === project.id) setProjectId('');
      setNoticeBanner({ text: `已删除空知识库「${project.name}」。` });
    } catch (err) {
      setNoticeBanner({
        text: err instanceof Error ? err.message : '删除知识库失败，请稍后重试。',
        error: true,
      });
    } finally {
      setProjectBusy(false);
    }
  };

  const handleDeleteDoc = async (docId: string) => {
    await apiJson(`/api/v1/workspace/documents/${docId}`, token, { method: 'DELETE' });
    setConfirmDeleteId(null);
    loadVisibleProjects();
    await loadData(searchQ, filterProjectId, docOffset, filterFolderId);
  };

  const handleMove = async (docId: string) => {
    if (!token || !moveTargetProjectId) return;
    setMoveBusy(true);
    setMoveError('');
    try {
      await apiJson(`/api/v1/workspace/documents/${encodeURIComponent(docId)}/move`, token, {
        method: 'PUT',
        body: JSON.stringify({
          target_project_id: moveTargetProjectId,
          target_folder_id: moveTargetFolderId || null,
        }),
      });
      setMovingDocId(null);
      setMoveTargetProjectId('');
      setMoveTargetFolderId('');
      setNoticeBanner({ text: '已移动文档并同步更新访问权限。' });
      loadVisibleProjects();
      await loadData(searchQ, filterProjectId, 0, filterFolderId);
    } catch (err) {
      setMoveError(err instanceof Error ? err.message : '移动失败，请稍后重试。');
    } finally {
      setMoveBusy(false);
    }
  };

  const activeProject = filterProjectId
    ? visibleProjects.find((p) => p.id === filterProjectId) ?? projects.find((p) => p.id === filterProjectId) ?? null
    : null;
  const activeFolder = filterFolderId && filterFolderId !== '__root__'
    ? folders.find((f) => f.id === filterFolderId) ?? null
    : null;
  const canEditActiveProject = Boolean(filterProjectId && projects.some((p) => p.id === filterProjectId));

  // 合并展示全部可见库（优先使用可写库里的最新元数据，避免新建/改名后显示滞后）
  const sidebarProjects = visibleProjects.map(
    (vp) => projects.find((wp) => wp.id === vp.id) ?? vp,
  );
  for (const wp of projects) {
    if (!sidebarProjects.some((p) => p.id === wp.id)) sidebarProjects.unshift(wp);
  }

  const handleExportSkill = async (project: ProjectItem) => {
    if (!token || exportingSkill) return;
    setExportingSkill(true);
    setNoticeBanner(null);
    try {
      const resp = await fetchWithAuth(
        `/api/v1/workspace/projects/${encodeURIComponent(project.id)}/export-skill`,
        token,
      );
      if (!resp.ok) {
        let msg = `导出失败（HTTP ${resp.status}）`;
        try {
          const data = (await resp.json()) as { detail?: string };
          if (data.detail) msg = data.detail;
        } catch {
          // 保持默认错误文案
        }
        setNoticeBanner({ text: msg, error: true });
        return;
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      const cd = resp.headers.get('content-disposition') || '';
      const m = cd.match(/filename="([^"]+)"/);
      a.download = m?.[1] || `kb-${project.id}.zip`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNoticeBanner({ text: `已导出知识库「${project.name}」的 Skill 胶囊包（已脱敏、不含 allowed-tools）。` });
    } catch {
      setNoticeBanner({ text: '导出 Skill 失败，请检查网络后重试。', error: true });
    } finally {
      setExportingSkill(false);
    }
  };

  return (
    <div className="flex flex-col gap-5 lg:flex-row lg:items-start">
      {/* 左侧分栏：知识库空间 + 当前选中库的目录树（桌面端 sticky） */}
      <aside className="hidden lg:flex lg:w-[272px] shrink-0 flex-col rounded-2xl border border-slate-200/80 bg-white p-3.5 shadow-xs lg:sticky lg:top-20 min-h-[260px] max-h-[calc(100vh-6rem)] overflow-y-auto space-y-2">
        <div className="flex items-center justify-between gap-2 px-1 pb-1.5 border-b border-slate-100">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
            <span>知识库空间</span>
            <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-slate-500">
              {sidebarProjects.length}
            </span>
          </div>
          {canManageProjects && token && userScope && (
            <button
              type="button"
              disabled={projectBusy}
              onClick={() => setProjectModal({ open: true, mode: 'create', project: null })}
              className={`inline-flex h-7 items-center gap-1 rounded-lg px-2 text-[11px] font-medium transition ${
                hasPendingCreate
                  ? 'bg-amber-100 text-amber-800 hover:bg-amber-200'
                  : 'bg-slate-900 text-white hover:bg-slate-800'
              }`}
            >
              <Plus className="h-3 w-3" />
              {hasPendingCreate ? '恢复创建' : '新建'}
            </button>
          )}
        </div>

        <nav aria-label="知识库导航" className="space-y-0.5">
          <button
            type="button"
            onClick={() => selectScope('', '')}
            className={`flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-left text-xs transition ${
              !filterProjectId
                ? 'bg-indigo-50 font-semibold text-indigo-700'
                : 'text-slate-700 hover:bg-slate-100'
            }`}
          >
            <span className="flex min-w-0 items-center gap-2">
              <Layers className="h-3.5 w-3.5 shrink-0 opacity-80" />
              <span className="truncate">全部知识库</span>
            </span>
            {sidebarProjects.some((p) => typeof p.doc_count === 'number') && (
              <span className="shrink-0 rounded-full bg-white/80 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-slate-500">
                {sidebarProjects.reduce((sum, p) => sum + (p.doc_count ?? 0), 0)}
              </span>
            )}
          </button>

          {sidebarProjects.length === 0 ? (
            <p className="px-2.5 py-4 text-center text-[11px] text-slate-400">
              暂无可见知识库
            </p>
          ) : (
            sidebarProjects.map((proj) => {
              const isSelected = filterProjectId === proj.id;
              return (
                <div key={proj.id}>
                  <div
                    className={`group flex items-center justify-between gap-1 rounded-xl px-2.5 py-2 text-xs transition ${
                      isSelected
                        ? 'bg-indigo-50 font-semibold text-indigo-700'
                        : 'text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => selectScope(proj.id, '')}
                      className="flex min-w-0 flex-1 items-center gap-2 text-left"
                      title={proj.description || proj.name}
                    >
                      {proj.is_public ? (
                        <FolderOpen className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                      ) : (
                        <FolderLock className="h-3.5 w-3.5 shrink-0 text-slate-500" />
                      )}
                      <span className="truncate">{proj.name}</span>
                    </button>
                    {canManageProjects ? (
                      <div className="group/actions relative flex shrink-0 items-center">
                        {typeof proj.doc_count === 'number' && (
                          <span className="rounded-full bg-slate-100/90 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-slate-500 transition-opacity group-hover:opacity-0 group-focus-within/actions:opacity-0">
                            {proj.doc_count}
                          </span>
                        )}
                        <div className={`absolute right-0 flex items-center gap-0.5 rounded-md pl-1 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within/actions:opacity-100 ${
                          isSelected ? 'bg-indigo-50' : 'bg-slate-100'
                        }`}>
                          <button
                            type="button"
                            title="编辑知识库"
                            aria-label={`编辑 ${proj.name}`}
                            disabled={projectBusy}
                            onClick={() => setProjectModal({ open: true, mode: 'edit', project: proj })}
                            className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-indigo-600"
                          >
                            <Pencil className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            title="删除空知识库"
                            aria-label={`删除 ${proj.name}`}
                            disabled={projectBusy}
                            onClick={() => void handleDeleteProject(proj)}
                            className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-rose-600"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    ) : (
                      typeof proj.doc_count === 'number' && (
                        <span className="shrink-0 rounded-full bg-slate-100/90 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-slate-500">
                          {proj.doc_count}
                        </span>
                      )
                    )}
                  </div>

                  {isSelected && (
                    <WorkspaceFolderTree
                      token={token}
                      projectId={proj.id}
                      folders={folders}
                      selectedFolderId={filterFolderId}
                      canEdit={canEditActiveProject}
                      onSelectFolder={(fldId) => selectScope(proj.id, fldId)}
                      onRefreshFolders={() => loadFolders(proj.id)}
                      onNotice={(text) => setNoticeBanner({ text })}
                    />
                  )}
                </div>
              );
            })
          )}
        </nav>
      </aside>

      {/* 右侧主栏：桌面端锁定视口高度 + 表内滚动 + 吸顶表头 + 固定底部分页 */}
      <div className="min-w-0 flex-1">
        <section className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:h-[calc(100dvh-10.5rem)] lg:min-h-[480px]">
          <div className="flex shrink-0 flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <FileText className="h-4 w-4 shrink-0 text-indigo-600" />
                <h1 className="truncate text-base font-semibold text-slate-900">
                  {activeProject ? activeProject.name : '全部知识库文档'}
                </h1>
                {activeProject && (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      activeProject.is_public
                        ? 'bg-emerald-50 text-emerald-700'
                        : 'bg-slate-100 text-slate-600'
                    }`}
                  >
                    {activeProject.is_public ? '空间内可见' : '私密'}
                  </span>
                )}
                {filterFolderId === '__root__' && (
                  <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-medium text-indigo-700">
                    未分类
                  </span>
                )}
                {activeFolder && (
                  <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-medium text-indigo-700">
                    目录：{activeFolder.name}
                  </span>
                )}
                <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium tabular-nums text-slate-600">
                  {loadingDocs && <Loader2 className="h-3 w-3 animate-spin text-indigo-500" />}
                  共 {docTotal} 篇
                </span>
              </div>
              <p className="mt-1 truncate text-xs text-slate-500">
                {activeProject?.description ||
                  '按知识库与目录浏览、筛选、导入或整理文档，上传后自动脱敏并建立语义索引。'}
              </p>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              {activeProject && (
                <button
                  type="button"
                  disabled={exportingSkill}
                  onClick={() => void handleExportSkill(activeProject)}
                  className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                >
                  {exportingSkill ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                  导出 Skill
                </button>
              )}
              {canManageProjects && activeProject && (
                <button
                  type="button"
                  onClick={() => setProjectModal({ open: true, mode: 'edit', project: activeProject })}
                  className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-600 hover:bg-slate-50"
                >
                  <Pencil className="h-3.5 w-3.5" /> 设置
                </button>
              )}
              {canManageProjects && (
                <button
                  type="button"
                  onClick={() => setProjectModal({ open: true, mode: 'create', project: null })}
                  className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs text-slate-700 hover:bg-slate-50 lg:hidden"
                >
                  <Plus className="h-3.5 w-3.5" /> 新建库
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  if (filterProjectId && projects.some((p) => p.id === filterProjectId)) {
                    setProjectId(filterProjectId);
                  }
                  setShowIngest(true);
                }}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 text-xs font-medium text-white shadow-xs transition hover:bg-indigo-700"
              >
                <Plus className="h-3.5 w-3.5" />
                导入知识
              </button>
            </div>
          </div>

          {canManageProjects && (
            <div className="flex h-9 shrink-0 items-center border-b border-slate-100">
              <div role="tablist" aria-label="知识库内容视图" className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs">
                <button
                  type="button"
                  role="tab"
                  aria-selected={listMode === 'docs'}
                  onClick={() => setListMode('docs')}
                  className={`inline-flex h-7 items-center rounded-md px-3 font-medium transition ${
                    listMode === 'docs'
                      ? 'bg-white text-slate-900 shadow-2xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  文档列表
                  <span className="ml-1.5 font-mono text-[10px] tabular-nums text-slate-400">{docTotal}</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={listMode === 'jobs'}
                  onClick={() => setListMode('jobs')}
                  className={`inline-flex h-7 items-center rounded-md px-3 font-medium transition ${
                    listMode === 'jobs'
                      ? 'bg-white text-slate-900 shadow-2xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  入库同步任务
                  <span className="ml-1.5 font-mono text-[10px] tabular-nums text-slate-400">{jobsBadgeTotal}</span>
                </button>
              </div>
            </div>
          )}

          {listMode === 'docs' && (
            <>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void loadData(searchQ, filterProjectId, 0, filterFolderId);
            }}
            className="flex min-h-8 shrink-0 flex-wrap items-center gap-2"
          >
            {/* 窄屏回退下拉（桌面端由左栏统一选库） */}
            <select
              aria-label="按知识库筛选文档"
              value={filterProjectId}
              onChange={(e) => selectScope(e.target.value, '')}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-700 lg:hidden"
            >
              <option value="">全部知识库</option>
              {sidebarProjects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
            <div className="relative flex-1 min-w-[200px] max-w-sm">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="按标题过滤文档…"
                className="h-8 w-full rounded-lg border border-slate-300 pl-8 pr-3 text-xs text-slate-900 outline-none focus:border-indigo-400"
              />
            </div>
            <button
              type="submit"
              className="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              筛选
            </button>
            {(searchQ || filterFolderId) && (
              <button
                type="button"
                onClick={() => {
                  setSearchQ('');
                  selectScope(filterProjectId, '');
                }}
                className="h-8 rounded-lg px-2 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-700"
              >
                重置
              </button>
            )}
          </form>

          {noticeBanner && (
            <div
              role={noticeBanner.error ? 'alert' : 'status'}
              className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs ${
                noticeBanner.error
                  ? 'border-amber-200 bg-amber-50 text-amber-800'
                  : 'border-emerald-200 bg-emerald-50 text-emerald-800'
              }`}
            >
              <span>{noticeBanner.text}</span>
              <button
                type="button"
                aria-label="关闭提示"
                onClick={() => setNoticeBanner(null)}
                className="rounded p-0.5 hover:bg-black/5"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {listError && <p role="alert" className="text-sm text-rose-700">文档加载失败，请重新筛选。</p>}

          <div ref={docsScrollRef} className="kb-thin-scroll min-h-[260px] flex-1 overflow-auto">
            {loadingDocs && docs.length === 0 ? (
              <div className="space-y-2 py-2" aria-label="正在加载文档">
                {[0, 1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-10 animate-pulse rounded-xl bg-slate-100/80" />
                ))}
              </div>
            ) : !loadingDocs && docs.length === 0 ? (
              <div className="flex h-full min-h-[240px] flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 px-4 text-center text-xs text-slate-400">
                当前范围内暂无文档，可点击右上角「导入知识」添加内容
              </div>
            ) : (
              <div
                className={`transition-opacity duration-150 ${
                  loadingDocs ? 'pointer-events-none opacity-60' : 'opacity-100'
                }`}
                aria-busy={loadingDocs}
              >
              <table className="w-full table-fixed text-left text-xs">
                <colgroup>
                  <col />
                  <col className="hidden sm:table-column w-24" />
                  <col className="hidden xl:table-column w-40" />
                  <col className="w-[144px]" />
                </colgroup>
                <thead className="sticky top-0 z-10 bg-white shadow-[inset_0_-1px_0_0_#f1f5f9]">
                  <tr className="text-slate-500">
                    <th className="py-2 pr-3 font-medium">标题</th>
                    <th className="hidden sm:table-cell py-2 px-2 font-medium">权威层级</th>
                    <th className="hidden xl:table-cell py-2 px-2 font-medium">来源 / 模式</th>
                    <th className="py-2 pl-2 pr-3 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {docs.map((d) => (
                    <tr key={d.id} className="hover:bg-slate-50/70" title={`ID：${d.id}`}>
                      <td className="py-2 pr-3">
                        <WorkspaceDocumentLink
                          documentId={d.id}
                          onOpen={onOpenDocument}
                          className="block truncate font-medium text-slate-800 hover:text-indigo-700 hover:underline"
                        >
                          {d.title}
                        </WorkspaceDocumentLink>
                      </td>
                      <td className="hidden sm:table-cell py-2 px-2 whitespace-nowrap">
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
                      <td
                        className="hidden xl:table-cell py-2 px-2 whitespace-nowrap truncate text-slate-500"
                        title={`${d.source_system} · ${d.ingest_mode}`}
                      >
                        {formatSourceSystem(d.source_system)} · {formatIngestMode(d.ingest_mode)}
                      </td>
                      <td className="py-2 pl-2 pr-3 text-right whitespace-nowrap">
                        {confirmDeleteId === d.id ? (
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => void handleDeleteDoc(d.id)}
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
                            {projects.length > 0 && (
                              <button
                                type="button"
                                onClick={() => {
                                  setMovingDocId(d.id);
                                  setMoveTargetProjectId(d.project_id);
                                  setMoveTargetFolderId(d.folder_id || '');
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
          </div>

          {docTotal > 0 && (
            <TablePagination
              total={docTotal}
              pageSize={docPageSize}
              offset={docOffset}
              loading={loadingDocs}
              unit="篇"
              onOffsetChange={(nextOff) => void loadData(searchQ, filterProjectId, nextOff, filterFolderId, docPageSize)}
              onPageSizeChange={(nextSize) => {
                setDocPageSize(nextSize);
                void loadData(searchQ, filterProjectId, 0, filterFolderId, nextSize);
              }}
            />
          )}
            </>
          )}

          {canManageProjects && listMode === 'jobs' && (
            <>
              <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-2">
                <select
                  aria-label="筛选任务状态"
                  value={jobsStatus}
                  onChange={(e) => {
                    setJobsStatus(e.target.value);
                    setJobsOffset(0);
                  }}
                  className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-700"
                >
                  <option value="">全部状态</option>
                  <option value="queued">排队中</option>
                  <option value="processing">处理中</option>
                  <option value="indexed">已完成</option>
                  <option value="failed">失败</option>
                </select>
                <button
                  type="button"
                  disabled={loadingJobs}
                  onClick={() => void loadJobs(jobsStatus, jobsOffset, jobsPageSize)}
                  className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-3 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loadingJobs ? 'animate-spin' : ''}`} />
                  刷新
                </button>
              </div>
              <div ref={jobsScrollRef} className="kb-thin-scroll min-h-[260px] flex-1 overflow-auto">
                {loadingJobs && jobs.length === 0 ? (
                  <div className="py-10 text-center text-xs text-slate-400">正在加载入库记录…</div>
                ) : !loadingJobs && jobs.length === 0 ? (
                  <div className="flex h-full min-h-[240px] items-center justify-center rounded-xl border border-dashed border-slate-200 text-center text-xs text-slate-400">
                    暂无匹配的入库任务记录
                  </div>
                ) : (
                  <div
                    className={`transition-opacity duration-150 ${
                      loadingJobs ? 'pointer-events-none opacity-60' : 'opacity-100'
                    }`}
                    aria-busy={loadingJobs}
                  >
                    <table className="w-full table-fixed text-left text-xs">
                      <colgroup>
                        <col />
                        <col className="hidden md:table-column w-24" />
                        <col className="w-[68px]" />
                        <col className="hidden md:table-column w-[92px]" />
                        <col className="hidden sm:table-column w-[136px]" />
                      </colgroup>
                      <thead className="sticky top-0 z-10 bg-white shadow-[inset_0_-1px_0_0_#f1f5f9]">
                        <tr className="text-slate-500 whitespace-nowrap">
                          <th className="py-2 pr-2 font-medium">文档 / 来源</th>
                          <th className="hidden md:table-cell py-2 px-2 font-medium">所属知识库</th>
                          <th className="py-2 px-2 font-medium">状态</th>
                          <th className="hidden md:table-cell py-2 px-2 font-medium">错误信息</th>
                          <th className="hidden sm:table-cell py-2 pl-2 pr-3 text-right font-medium">时间</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {jobs.map((j) => (
                          <tr key={j.id} className="hover:bg-slate-50/70" title={`任务 ID：${j.id} · 外部 ID：${j.external_id}`}>
                            <td className="py-2 pr-2">
                              {j.document_id && j.document_title ? (
                                <WorkspaceDocumentLink
                                  documentId={j.document_id}
                                  onOpen={onOpenDocument}
                                  className="block truncate font-medium text-slate-900 hover:text-indigo-700"
                                >
                                  {j.document_title}
                                </WorkspaceDocumentLink>
                              ) : (
                                <div className="truncate font-medium text-slate-700">
                                  {formatSourceSystem(j.source_system)}
                                </div>
                              )}
                              <div className="mt-0.5 truncate text-[11px] text-slate-400">
                                {formatSourceSystem(j.source_system)} · 版本 v{j.generation}
                              </div>
                            </td>
                            <td className="hidden md:table-cell py-2 px-2 truncate text-[11px] text-slate-600" title={j.project_name || ''}>
                              {j.project_name || '—'}
                            </td>
                            <td className="py-2 px-2 whitespace-nowrap">
                              <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                j.status === 'indexed' ? 'bg-emerald-50 text-emerald-700'
                                  : j.status === 'failed' ? 'bg-rose-50 text-rose-700'
                                    : 'bg-amber-50 text-amber-700'
                              }`}>{formatJobStatus(j.status)}</span>
                            </td>
                            <td className="hidden md:table-cell py-2 px-2 truncate text-rose-600" title={j.error_message ?? ''}>
                              {j.error_message || '—'}
                            </td>
                            <td className="hidden sm:table-cell py-2 pl-2 pr-3 text-right font-mono text-[11px] text-slate-400 whitespace-nowrap">
                              {j.created_at ? j.created_at.replace('T', ' ').slice(0, 19) : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
              {jobsTotal > 0 && (
                <TablePagination
                  total={jobsTotal}
                  pageSize={jobsPageSize}
                  offset={jobsOffset}
                  loading={loadingJobs}
                  unit="条"
                  onOffsetChange={(nextOff) => setJobsOffset(nextOff)}
                  onPageSizeChange={(nextSize) => {
                    setJobsPageSize(nextSize);
                    setJobsOffset(0);
                  }}
                />
              )}
            </>
          )}
        </section>
      </div>

      {/* 弹窗 1：导入知识 */}
      <KnowledgeImportModal
        open={showIngest}
        onClose={() => setShowIngest(false)}
        token={token}
        userScope={userScope}
        projects={projects}
        projectError={projectError}
        initialProjectId={projectId}
        draft={draft}
        onClearDraft={onClearDraft}
        onImported={async (message) => {
          setNoticeBanner({ text: message });
          loadVisibleProjects();
          await loadData(searchQ, filterProjectId, 0, filterFolderId);
        }}
      />

      {/* 弹窗 2：新建 / 编辑知识库 */}
      {token && userScope && (
        <ProjectEditorModal
          open={projectModal.open}
          mode={projectModal.mode}
          project={projectModal.project}
          token={token}
          scope={userScope}
          onClose={() => setProjectModal({ open: false, mode: 'create', project: null })}
          onSaved={(updated, message) => {
            loadWritableProjects();
            loadVisibleProjects();
            setProjects((cur) => cur.some((p) => p.id === updated.id)
              ? cur.map((p) => p.id === updated.id ? updated : p)
              : [updated, ...cur]);
            setVisibleProjects((cur) => cur.some((p) => p.id === updated.id)
              ? cur.map((p) => p.id === updated.id ? updated : p)
              : [updated, ...cur]);
            setNoticeBanner({ text: message });
          }}
        />
      )}

      {/* 弹窗 3：移动文档（支持同库目录或跨库移动） */}
      {movingDocId && (() => {
        const doc = docs.find((item) => item.id === movingDocId);
        if (!doc) return null;
        const currentProj =
          projects.find((p) => p.id === doc.project_id) ??
          visibleProjects.find((p) => p.id === doc.project_id);
        const closeMove = () => {
          if (moveBusy) return;
          setMovingDocId(null);
          setMoveTargetProjectId('');
          setMoveTargetFolderId('');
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
                    移动文档到其他知识库或目录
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
                      setMoveTargetFolderId('');
                      setMoveError('');
                    }}
                    className="h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs font-normal text-slate-900"
                  >
                    <option value="">请选择目标知识库</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}{p.id === doc.project_id ? '（当前）' : ''}
                      </option>
                    ))}
                  </select>
                </label>
                {moveTargetProjectId && (
                  <label className="grid gap-1.5 text-xs font-medium text-slate-700">
                    目标目录（选填）
                    <select
                      aria-label="选择目标目录"
                      value={moveTargetFolderId}
                      disabled={moveBusy}
                      onChange={(e) => {
                        setMoveTargetFolderId(e.target.value);
                        setMoveError('');
                      }}
                      className="h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs font-normal text-slate-900"
                    >
                      <option value="">根目录（不放入子目录）</option>
                      {moveFolders.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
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
