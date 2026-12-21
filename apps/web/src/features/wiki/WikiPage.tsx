import { useEffect, useState } from 'react';
import { FilePlus2 } from 'lucide-react';
import { apiJson, type DocumentDetail, type DocumentItem, type ProjectItem } from '../../api/client';
import { formatAuthorityTier } from '../../api/documentLabels';
import { SimpleMarkdown } from '../../components/ui/SimpleMarkdown';
import { useConfirm } from '../../components/ui/ConfirmDialog';
import { WorkspaceDocumentLink } from '../../components/ui/WorkspaceDocumentLink';

interface Draft {
  externalId: string;
  projectId: string;
  title: string;
  content: string;
}

export function WikiPage({
  token,
  documentId,
  chunkId,
  onOpenDocument,
}: {
  token: string | undefined;
  documentId?: string;
  chunkId?: string;
  onOpenDocument: (id?: string) => void;
}) {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const confirm = useConfirm();
  const [projectError, setProjectError] = useState(false);
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [docsTotal, setDocsTotal] = useState(0);
  const [docsOffset, setDocsOffset] = useState(0);
  const [searchQ, setSearchQ] = useState('');
  const [listStatus, setListStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [detail, setDetail] = useState<DocumentDetail>();
  const [detailError, setDetailError] = useState('');
  const [draft, setDraft] = useState<Draft>();
  const [saving, setSaving] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [editingDoc, setEditingDoc] = useState<{
    id: string;
    title: string;
    content: string;
    authority_tier: 'reference' | 'curated' | 'official';
    current_version?: number;
  } | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versions, setVersions] = useState<{ version: number; status: string; chunk_count: number; created_at: string | null }[]>([]);
  const [previewDraft, setPreviewDraft] = useState(false);
  const [saveStatus, setSaveStatus] = useState<{ message: string; documentId?: string }>();
  const currentDocument = detail?.id === documentId ? detail : undefined;

  useEffect(() => {
    setProjects([]);
    setDocs([]);
    setListStatus('loading');
    setDraft(undefined);
    setSaveStatus(undefined);
    if (!token) return;
    const controller = new AbortController();
    const options = { signal: controller.signal };
    setProjectError(false);
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/writable-projects', token, options)
      .then(({ projects: writable }) => {
        if (!controller.signal.aborted) setProjects(writable);
      }).catch(() => {
        if (!controller.signal.aborted) setProjectError(true);
      });
    const qs = new URLSearchParams({ limit: '20', offset: String(docsOffset) });
    if (searchQ.trim()) qs.set('q', searchQ.trim());
    void apiJson<{ documents: DocumentItem[]; total?: number }>(`/api/v1/workspace/documents?${qs.toString()}`, token, options)
      .then(({ documents, total }) => {
        if (controller.signal.aborted) return;
        setDocs(documents);
        setDocsTotal(typeof total === 'number' ? total : documents.length);
        setListStatus('ready');
      }).catch(() => {
        if (!controller.signal.aborted) setListStatus('error');
      });
    return () => controller.abort();
  }, [token, refresh, docsOffset, searchQ]);

  useEffect(() => {
    setDetail(undefined);
    setDetailError('');
    setVersionsOpen(false);
    setVersions([]);
    if (!documentId || !token) return;
    const controller = new AbortController();
    const query = chunkId ? `?chunk_id=${encodeURIComponent(chunkId)}` : '';
    void apiJson<DocumentDetail>(`/api/v1/workspace/documents/${encodeURIComponent(documentId)}${query}`, token, {
      signal: controller.signal,
    }).then((result) => {
      if (!controller.signal.aborted) setDetail(result);
    }).catch(() => {
      if (!controller.signal.aborted) setDetailError('无法查看此文档。请确认链接和访问权限后重试。');
    });
    return () => controller.abort();
  }, [documentId, chunkId, token, refresh]);

  async function saveEdit() {
    if (!editingDoc || saving || !editingDoc.title.trim() || !editingDoc.content.trim()) return;
    setSaving(true);
    setSaveStatus(undefined);
    try {
      const updated = await apiJson<{ document_id?: string; generation?: number }>(
        `/api/v1/workspace/documents/${encodeURIComponent(editingDoc.id)}`,
        token,
        {
          method: 'PATCH',
          body: JSON.stringify({
            title: editingDoc.title.trim(),
            content: editingDoc.content,
            authority_tier: editingDoc.authority_tier,
            expected_version: editingDoc.current_version,
          }),
        },
      );
      setEditingDoc(null);
      setSaveStatus({
        message: `已保存新版本${updated.generation ? ` v${updated.generation}` : ''}，向量索引已同步更新。`,
        documentId: updated.document_id || editingDoc.id,
      });
      setRefresh((v) => v + 1);
    } catch (error) {
      const msg = error instanceof Error ? error.message : '';
      setSaveStatus({
        message: msg.includes('409')
          ? '文档已被他人更新为新版本，当前编辑内容已保留，请先刷新核对后再保存。'
          : msg.includes('403')
            ? '您没有该文档的编辑权限或无权直接升格权威层级。'
            : '保存失败，请核对内容后重试。',
      });
    } finally {
      setSaving(false);
    }
  }

  function startDraft(source?: DocumentDetail) {
    // 另存使用新的外部编号，同一草稿重试沿用该编号，避免覆盖来源记录。
    setDraft({
      externalId: `WEB-${crypto.randomUUID()}`,
      projectId: '',
      title: source?.title ? `${source.title}（副本）` : '',
      content: source?.content ?? '',
    });
    setSaveStatus(undefined);
    setPreviewDraft(false);
    onOpenDocument();
  }

  async function saveDraft() {
    if (!token || !draft || saving || !draft.projectId || !draft.content.trim()) return;
    setSaving(true);
    setSaveStatus(undefined);
    try {
      const result = await apiJson<{ status: string; document_id?: string; title?: string }>('/api/v1/workspace/ingest', token, {
        method: 'POST',
        body: JSON.stringify({
          project_id: draft.projectId,
          title: draft.title.trim() || null,
          content: draft.content,
          ingest_mode: 'raw',
          external_id: draft.externalId,
        }),
      });
      if (result.status === 'indexed' && result.document_id) {
        setDraft(undefined);
        setSaveStatus({ message: '文档已入库。', documentId: result.document_id });
        // 刷新目录回到第 1 页并更新总数，保留已确认的入库结果。
        setDocsOffset(0);
        setRefresh((v) => v + 1);
      } else if (result.status === 'pending_review') {
        setDraft(undefined);
        setSaveStatus({ message: '文档已提交审核。' });
      } else {
        const message = result.status === 'discarded'
          ? '本次内容未进入知识库，请修改后重试。' : '入库状态待确认，请勿重复提交。';
        setSaveStatus({ message });
      }
    } catch {
      setSaveStatus({ message: '未能确认入库结果。检查文档目录后，可重试当前草稿。' });
    } finally {
      setSaving(false);
    }
  }

  if (!token) return <p className="rounded-xl border border-slate-200 bg-white p-5 text-sm">登录后查看授权文档。</p>;

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(13rem,1fr)_3fr]">
      <aside aria-label="文档目录" className="rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between gap-2">
          <h1 className="text-sm font-semibold">文档目录</h1>
          <button type="button" disabled={saving || !projects.length} onClick={() => startDraft()}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs disabled:opacity-50">
            <FilePlus2 className="h-4 w-4" /> 新建文档
          </button>
        </div>
        {projectError && <p role="alert" className="mt-2 text-xs text-rose-700">可写知识库加载失败，仍可阅读文档。</p>}
        <input
          value={searchQ}
          onChange={(e) => {
            setSearchQ(e.target.value);
            setDocsOffset(0);
          }}
          placeholder="搜索文档标题…"
          className="mt-2.5 w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-400"
        />
        <div className="mt-3 max-h-64 space-y-1 overflow-auto lg:max-h-[62vh]">
          {listStatus === 'loading' && <p role="status" className="text-sm text-slate-500">正在加载目录…</p>}
          {listStatus === 'error' && <p role="alert" className="text-sm text-rose-700">目录加载失败，请刷新重试。</p>}
          {listStatus === 'ready' && !docs.length && <p className="text-sm text-slate-500">暂无可查看的文档。</p>}
          {docs.map((doc) => (
            <WorkspaceDocumentLink key={doc.id} documentId={doc.id} onOpen={onOpenDocument}
              current={doc.id === documentId}
              className="block rounded-lg px-2.5 py-2 text-sm hover:bg-slate-100 aria-[current=page]:bg-indigo-50">
              <span className="block truncate font-medium">{doc.title}</span>
              <span className="text-xs text-slate-500">{formatAuthorityTier(doc.authority_tier)} · v{doc.current_version}</span>
            </WorkspaceDocumentLink>
          ))}
        </div>
        {docsTotal > 20 && (
          <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2.5 text-[11px] text-slate-500">
            <span>{Math.floor(docsOffset / 20) + 1}/{Math.max(1, Math.ceil(docsTotal / 20))} · 共{docsTotal}篇</span>
            <div className="inline-flex gap-1">
              <button type="button" disabled={docsOffset === 0} onClick={() => setDocsOffset(Math.max(0, docsOffset - 20))}
                className="rounded border border-slate-200 px-1.5 py-0.5 hover:bg-slate-50 disabled:opacity-40">上页</button>
              <button type="button" disabled={docsOffset + 20 >= docsTotal} onClick={() => setDocsOffset(docsOffset + 20)}
                className="rounded border border-slate-200 px-1.5 py-0.5 hover:bg-slate-50 disabled:opacity-40">下页</button>
            </div>
          </div>
        )}
      </aside>

      <section aria-label="文档内容" className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5">
        {documentId ? (
          detailError ? <p role="alert" className="text-sm text-rose-700">{detailError}</p> :
          currentDocument ? (
            <article>
              <header className="mb-5 flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
                <div>
                  <h2 className="text-lg font-semibold">{currentDocument.title}</h2>
                  <p className="mt-1 text-xs text-slate-500">当前版本 v{currentDocument.current_version} · {formatAuthorityTier(currentDocument.authority_tier)}</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() =>
                      setEditingDoc({
                        id: currentDocument.id,
                        title: currentDocument.title,
                        content: currentDocument.content,
                        current_version: currentDocument.current_version,
                        authority_tier:
                          currentDocument.authority_tier === 'official' || currentDocument.authority_tier === 'curated'
                            ? currentDocument.authority_tier
                            : 'reference',
                      })
                    }
                    className="inline-flex h-8 items-center rounded-lg bg-slate-900 px-3 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    编辑
                  </button>
                  <button type="button" disabled={saving || !projects.length} onClick={() => startDraft(currentDocument)}
                    className="inline-flex h-8 items-center rounded-lg border border-slate-200 px-3 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                    另存为文档
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const md = `# ${currentDocument.title}\n\n${currentDocument.content}\n`;
                      const blob = new Blob([md], { type: 'text/markdown;charset=utf-8;' });
                      const url = URL.createObjectURL(blob);
                      const a = document.createElement('a');
                      a.href = url;
                      a.download = `${currentDocument.title.replace(/[\\/:*?"<>|]/g, '_')}.md`;
                      a.click();
                      URL.revokeObjectURL(url);
                    }}
                    className="inline-flex h-8 items-center rounded-lg border border-slate-200 px-3 text-xs text-slate-600 hover:bg-slate-50"
                  >
                    导出 .md
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const next = !versionsOpen;
                      setVersionsOpen(next);
                      if (next && token) {
                        void apiJson<{ versions: { version: number; status: string; chunk_count: number; created_at: string | null }[] }>(
                          `/api/v1/workspace/documents/${encodeURIComponent(currentDocument.id)}/versions`,
                          token
                        )
                          .then((res) => setVersions(res.versions))
                          .catch(() => setVersions([]));
                      }
                    }}
                    className="inline-flex h-8 items-center rounded-lg border border-slate-200 px-3 text-xs text-slate-600 hover:bg-slate-50"
                  >
                    版本历史
                  </button>
                </div>
              </header>
              {versionsOpen && (
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs space-y-1.5">
                  <div className="font-medium text-slate-700">历史版本记录</div>
                  {versions.length === 0 ? (
                    <div className="text-slate-400">暂无版本记录</div>
                  ) : (
                    versions.map((v) => (
                      <div key={`${v.version}-${v.status}`} className="flex items-center justify-between gap-2 text-slate-600">
                        <span className="font-mono">v{v.version} · {v.status === 'active' ? '当前生效' : '历史'} · {v.chunk_count} 段</span>
                        <div className="inline-flex items-center gap-2">
                          <span className="font-mono text-[11px] text-slate-400">
                            {v.created_at ? v.created_at.replace('T', ' ').slice(0, 19) : '—'}
                          </span>
                          {v.version !== currentDocument.current_version && (
                            <button
                              type="button"
                              disabled={saving}
                              onClick={async () => {
                                if (!token) return;
                                const ok = await confirm({
                                  title: '恢复历史版本',
                                  description: `确认将 v${v.version} 恢复为新版本吗？（历史版本仍会保留）`,
                                  confirmText: '确认恢复',
                                  tone: 'primary',
                                });
                                if (!ok) return;
                                setSaving(true);
                                void apiJson<{ generation?: number }>(
                                  `/api/v1/workspace/documents/${encodeURIComponent(currentDocument.id)}/versions/${v.version}/restore`,
                                  token,
                                  { method: 'POST' },
                                )
                                  .then((res) => {
                                    setSaveStatus({
                                      message: `已从 v${v.version} 恢复为新版本${res.generation ? ` v${res.generation}` : ''}。`,
                                      documentId: currentDocument.id,
                                    });
                                    setVersionsOpen(false);
                                    setRefresh((n) => n + 1);
                                  })
                                  .catch((err) => {
                                    setSaveStatus({
                                      message: err instanceof Error && err.message.includes('403')
                                        ? '您没有权限恢复该文档版本。'
                                        : '恢复失败，请稍后重试。',
                                    });
                                  })
                                  .finally(() => setSaving(false));
                              }}
                              className="rounded border border-indigo-200 bg-white px-2 py-0.5 text-[11px] text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
                            >
                              恢复此版本
                            </button>
                          )}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}
              {editingDoc && editingDoc.id === currentDocument.id ? (
                <form onSubmit={(e) => { e.preventDefault(); void saveEdit(); }} className="space-y-3">
                  <label className="grid gap-1 text-sm font-medium text-slate-700">
                    标题
                    <input
                      value={editingDoc.title}
                      maxLength={500}
                      required
                      onChange={(e) => setEditingDoc({ ...editingDoc, title: e.target.value })}
                      className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900"
                    />
                  </label>
                  <label className="grid gap-1 text-sm font-medium text-slate-700">
                    权威层级
                    <select
                      value={editingDoc.authority_tier}
                      onChange={(e) =>
                        setEditingDoc({
                          ...editingDoc,
                          authority_tier: e.target.value as 'reference' | 'curated' | 'official',
                        })
                      }
                      className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal text-slate-900"
                    >
                      <option value="reference">参考资料</option>
                      <option value="curated">精选审校</option>
                      <option value="official">官方权威</option>
                    </select>
                  </label>
                  <label className="grid gap-1 text-sm font-medium text-slate-700">
                    正文（Markdown）
                    <textarea
                      value={editingDoc.content}
                      required
                      onChange={(e) => setEditingDoc({ ...editingDoc, content: e.target.value })}
                      className="min-h-64 rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm text-slate-900"
                    />
                  </label>
                  <div className="flex items-center gap-2">
                    <button
                      type="submit"
                      disabled={saving || !editingDoc.title.trim() || !editingDoc.content.trim()}
                      className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                    >
                      {saving ? '正在保存并更新索引…' : '保存新版本'}
                    </button>
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => setEditingDoc(null)}
                      className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50"
                    >
                      取消
                    </button>
                  </div>
                </form>
              ) : (
                <>
              {chunkId && (
                currentDocument.focused_chunk?.id === chunkId ? (
                  <section aria-label="引用片段" className="mb-4 rounded-xl border border-indigo-200 bg-indigo-50/50 p-4">
                    <h3 className="mb-2 text-sm font-semibold">当前版本引用片段</h3>
                    <p className="mb-3 text-xs text-slate-600">{currentDocument.focused_chunk.heading_path}</p>
                    <SimpleMarkdown content={currentDocument.focused_chunk.content} />
                  </section>
                ) : <p role="status" className="mb-4 text-sm text-slate-600">当前版本找不到原引用片段，已显示可访问正文。</p>
              )}
              {currentDocument.overview_l1 && (
                <details className="group mb-4 rounded-xl border border-slate-200 bg-slate-50/50 p-3">
                  <summary className="flex cursor-pointer list-none items-center justify-between text-sm font-medium text-slate-800 [&::-webkit-details-marker]:hidden">
                    <span>章节概览</span>
                    <span className="inline-block text-slate-400 transition-transform duration-150 group-open:rotate-90">
                      ›
                    </span>
                  </summary>
                  <div className="mt-3 border-t border-slate-200/70 pt-3"><SimpleMarkdown content={currentDocument.overview_l1} /></div>
                </details>
              )}
              <SimpleMarkdown content={currentDocument.content} />
              </>
              )}
            </article>
          ) : <p role="status" className="text-sm text-slate-500">正在加载文档…</p>
        ) : (
          <>
            {saveStatus && <p role="status" className="mb-4 text-sm text-slate-700">
              {saveStatus.message}{' '}
              {saveStatus.documentId && <WorkspaceDocumentLink documentId={saveStatus.documentId}
                onOpen={onOpenDocument} className="text-indigo-700 underline">查看文档</WorkspaceDocumentLink>}
            </p>}
            {draft ? (
              <form onSubmit={(event) => { event.preventDefault(); void saveDraft(); }} className="space-y-3">
                <h2 className="text-lg font-semibold">新文档草稿</h2>
                <fieldset disabled={saving} className="grid gap-3">
                  <label className="grid gap-1 text-sm">目标知识库
                    <select value={draft.projectId} onChange={(event) => setDraft({ ...draft, projectId: event.target.value })}
                      className="h-9 rounded-lg border border-slate-300 px-3" required>
                      <option value="">请选择可写知识库</option>
                      {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
                    </select>
                  </label>
                  <label className="grid gap-1 text-sm">标题 <span className="font-normal text-slate-400">（选填，留空将自动提取）</span>
                    <input value={draft.title} onChange={(event) => setDraft({ ...draft, title: event.target.value })}
                      placeholder="留空时优先取首行标题"
                      className="rounded-lg border border-slate-300 p-2" maxLength={500} />
                  </label>
                  <label className="grid gap-1 text-sm">Markdown 正文
                    <textarea value={draft.content} onChange={(event) => setDraft({ ...draft, content: event.target.value })}
                      className="min-h-56 rounded-lg border border-slate-300 p-2 font-mono" required />
                  </label>
                  <button type="button" aria-expanded={previewDraft}
                    onClick={() => setPreviewDraft(!previewDraft)}
                    className="w-fit rounded-lg border border-slate-200 px-3 py-1.5 text-sm">
                    {previewDraft ? '隐藏预览' : '预览草稿'}
                  </button>
                  {previewDraft && <div className="rounded-lg border border-slate-200 p-3">
                    <SimpleMarkdown content={draft.content} />
                  </div>}
                  <button type="submit" className="w-fit rounded-lg bg-slate-900 px-3 py-2 text-sm text-white">
                    {saving ? '正在入库…' : '提交入库'}
                  </button>
                </fieldset>
              </form>
            ) : !saveStatus && <p className="text-sm text-slate-500">选择目录中的文档，或新建文档。</p>}
          </>
        )}
      </section>
    </div>
  );
}
