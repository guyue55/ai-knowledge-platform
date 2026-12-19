import { useEffect, useState } from 'react';
import { BookMarked, Columns2, Eye, FilePlus2, Pencil, Save } from 'lucide-react';
import {
  apiJson,
  type DocumentDetail,
  type DocumentItem,
  type ProjectItem,
} from '../../api/client';
import { SimpleMarkdown } from '../../components/ui/SimpleMarkdown';

export function WikiPage({
  token,
  initialDocId,
  onClearInitialDoc,
}: {
  token: string | undefined;
  initialDocId?: string | null;
  onClearInitialDoc?: () => void;
}) {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [projectId, setProjectId] = useState('');
  const [externalId, setExternalId] = useState('');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [viewMode, setViewMode] = useState<'split' | 'edit' | 'preview'>('split');
  const [saving, setSaving] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);

  const loadList = async () => {
    if (!token) return;
    const [pRes, dRes] = await Promise.all([
      apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/projects', token),
      apiJson<{ documents: DocumentItem[] }>('/api/v1/workspace/documents?limit=25', token),
    ]);
    setProjects(pRes.projects);
    if (pRes.projects.length > 0 && !projectId) setProjectId(pRes.projects[0].id);
    setDocs(dRes.documents);
  };

  useEffect(() => {
    void loadList();
  }, [token]);

  useEffect(() => {
    if (initialDocId && token) {
      void openDocument(initialDocId);
      onClearInitialDoc?.();
    }
  }, [initialDocId, token]);

  const openDocument = async (docId: string) => {
    if (!token) return;
    setBanner(null);
    const detail = await apiJson<DocumentDetail>(`/api/v1/workspace/documents/${docId}`, token);
    setProjectId(detail.project_id);
    setExternalId(detail.external_id || '');
    setTitle(detail.title);
    setContent(detail.content);
  };

  const resetNew = () => {
    setExternalId('');
    setTitle('');
    setContent('# 文档标题\n\n## 背景与结论\n\n在此编写 Markdown 知识内容，保存后自动触发增量切块与向量索引。');
    setBanner(null);
  };

  const saveWiki = async () => {
    if (!projectId || !title.trim() || !content.trim()) return;
    setSaving(true);
    setBanner(null);
    try {
      const res = await apiJson<Record<string, unknown>>('/api/v1/workspace/ingest', token, {
        method: 'POST',
        body: JSON.stringify({
          project_id: projectId,
          title: title.trim(),
          content,
          ingest_mode: 'raw',
          external_id: externalId || undefined,
        }),
      });
      setBanner(`已保存并增量索引：文档 ${String(res.document_id)} · 分块数 ${String(res.chunk_count)}`);
      await loadList();
    } catch (err) {
      setBanner(`保存失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 h-[calc(100vh-7.5rem)]">
      {/* 左侧文档树 */}
      <aside className="lg:col-span-3 rounded-2xl border border-slate-200 bg-white p-3.5 shadow-sm flex flex-col overflow-hidden">
        <div className="flex items-center justify-between pb-3 border-b border-slate-100">
          <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <BookMarked className="h-4 w-4 text-indigo-600" />
            在线 Wiki 目录
          </div>
          <button
            type="button"
            onClick={resetNew}
            className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2 py-1 text-[11px] font-medium text-white hover:bg-slate-800"
          >
            <FilePlus2 className="h-3 w-3" /> 新建
          </button>
        </div>
        <div className="mt-2 flex-1 overflow-y-auto space-y-1">
          {docs.map((d) => (
            <button
              key={d.id}
              type="button"
              onClick={() => void openDocument(d.id)}
              className="w-full rounded-lg px-2.5 py-2 text-left text-xs hover:bg-slate-100 transition"
            >
              <div className="font-medium text-slate-800 truncate">{d.title}</div>
              <div className="text-[10px] text-slate-400 font-mono">
                {d.authority_tier} · v{d.current_version}
              </div>
            </button>
          ))}
        </div>
      </aside>

      {/* 右侧编辑与实时预览 */}
      <section className="lg:col-span-9 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm flex flex-col gap-3 overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 pb-3">
          <select
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="输入 Wiki 文档标题…"
            className="flex-1 min-w-[200px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium"
          />
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px]">
            {(
              [
                ['edit', '编辑', Pencil],
                ['split', '分栏', Columns2],
                ['preview', '阅读', Eye],
              ] as const
            ).map(([m, label, Icon]) => (
              <button
                key={m}
                type="button"
                onClick={() => setViewMode(m)}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 transition ${
                  viewMode === m ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-500'
                }`}
              >
                <Icon className="h-3 w-3" /> {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            disabled={saving || !projectId || !title.trim() || !content.trim()}
            onClick={() => void saveWiki()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? '增量索引中…' : '保存并入库'}
          </button>
        </div>

        {banner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs text-emerald-800">
            {banner}
          </div>
        )}

        <div
          className={`grid gap-3 flex-1 min-h-0 ${
            viewMode === 'split' ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1'
          }`}
        >
          {viewMode !== 'preview' && (
            <textarea
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="Markdown 编辑区…"
              className="h-full w-full resize-none rounded-xl border border-slate-200 bg-slate-50/40 p-3 font-mono text-xs leading-relaxed focus:border-indigo-400 focus:outline-none"
            />
          )}
          {viewMode !== 'edit' && (
            <div className="h-full overflow-y-auto rounded-xl border border-slate-200 bg-white p-4 text-slate-800">
              {content ? (
                <SimpleMarkdown content={content} />
              ) : (
                <span className="text-slate-400 text-xs">右侧实时 Markdown 排版预览…</span>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
