import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, ShieldAlert, XCircle } from 'lucide-react';
import { apiJson, type ReviewItem } from '../../api/client';
import { InlineNotice, StatusBadge } from '../../components/ui/Primitives';

export function ReviewPage({ token }: { token: string | undefined }) {
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [filter, setFilter] = useState<'all' | 'pending' | 'approved' | 'rejected'>('all');
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [loadStatus, setLoadStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState('');
  const loadGenRef = useRef(0);

  useEffect(() => {
    if (!token) return;
    const gen = ++loadGenRef.current;
    const controller = new AbortController();
    setLoadStatus('loading');
    setNextCursor(null);
    setHasMore(false);
    setLoadingMore(false);
    const query = filter === 'all' ? '' : `?review_status=${encodeURIComponent(filter)}`;
    void apiJson<{ items: ReviewItem[]; next_cursor?: string | null; has_more?: boolean }>(
      `/api/v1/reviews${query}`,
      token,
      { signal: controller.signal }
    )
      .then((res) => {
        if (controller.signal.aborted || gen !== loadGenRef.current) return;
        setItems(res.items);
        setNextCursor(res.next_cursor ?? null);
        setHasMore(Boolean(res.has_more));
        setLoadStatus('ready');
      })
      .catch(() => { if (!controller.signal.aborted && gen === loadGenRef.current) setLoadStatus('error'); });
    return () => controller.abort();
  }, [token, refresh, filter]);

  const loadMore = async () => {
    if (!token || !nextCursor || loadingMore) return;
    const gen = loadGenRef.current;
    setLoadingMore(true);
    try {
      const params = new URLSearchParams({ cursor: nextCursor });
      if (filter !== 'all') params.set('review_status', filter);
      const res = await apiJson<{ items: ReviewItem[]; next_cursor?: string | null; has_more?: boolean }>(
        `/api/v1/reviews?${params.toString()}`,
        token
      );
      if (gen !== loadGenRef.current) return;
      setItems((prev) => {
        const seen = new Set(prev.map((x) => x.id));
        return [...prev, ...res.items.filter((x) => !seen.has(x.id))];
      });
      setNextCursor(res.next_cursor ?? null);
      setHasMore(Boolean(res.has_more));
    } catch {
      if (gen === loadGenRef.current) setActionError('加载更多审核记录失败，请稍后重试。');
    } finally {
      if (gen === loadGenRef.current) setLoadingMore(false);
    }
  };

  const act = async (id: string, action: 'approve' | 'reject') => {
    if (busy || !token) return;
    setBusy(true);
    setActionError('');
    setNotice(null);
    try {
      const result = await apiJson<{ status: string }>(`/api/v1/reviews/${encodeURIComponent(id)}/${action}`, token, { method: 'POST' });
      if (result.status !== (action === 'approve' ? 'approved' : 'rejected')) {
        setActionError('审核状态待确认，请刷新后查看。');
      } else {
        setNotice(action === 'approve' ? '审核已批准。' : '审核已驳回。');
      }
    } catch {
      setActionError('未能确认审核结果，请查看刷新后的状态再决定是否重试。');
    } finally {
      // 写操作的结果和列表刷新分别反馈，避免把刷新失败显示成审核失败。
      setLoadStatus('loading');
      setRefresh((value) => value + 1);
      setBusy(false);
    }
  };

  const visible = items.filter((i) => filter === 'all' || i.status === filter);

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold text-slate-900">知识审核台（HITL 冲突裁决）</h1>
          <p className="text-xs text-slate-500">
            高影响规则、高频重复工单升格与冲突条目需经责任人确认后生效，全过程写入不可篡改审计表
          </p>
        </div>
        <div className="flex gap-1.5">
          {(
            [
              ['all', '全部'],
              ['pending', '待审核'],
              ['approved', '已批准'],
              ['rejected', '已驳回'],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              aria-pressed={filter === k}
              onClick={() => setFilter(k)}
              className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                filter === k ? 'bg-slate-900 text-white' : 'border border-slate-200 text-slate-600 hover:bg-slate-50'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {notice && <InlineNotice tone="success">{notice}</InlineNotice>}

      {actionError && <InlineNotice tone="error">{actionError}</InlineNotice>}
      {loadStatus === 'loading' && visible.length === 0 ? (
        <p role="status" className="text-sm text-slate-500">正在加载审核记录…</p>
      ) : loadStatus === 'error' ? (
        <div role="alert" className="text-sm text-rose-700">
          审核记录加载失败。{' '}
          <button type="button" onClick={() => setRefresh((value) => value + 1)} className="underline">重试</button>
        </div>
      ) : visible.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-200 py-10 text-center text-xs text-slate-400">
          当前筛选条件下暂无审核记录
        </div>
      ) : (
        <div
          className={`space-y-2.5 transition-opacity duration-150 ${
            loadStatus === 'loading' ? 'pointer-events-none opacity-60' : 'opacity-100'
          }`}
          aria-busy={loadStatus === 'loading'}
        >
          {visible.map((r) => (
            <div
              key={r.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-4 hover:bg-slate-50/60"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2 text-sm font-medium text-slate-900">
                  <ShieldAlert className="h-4 w-4 text-amber-500" />
                  <span>{r.reason}</span>
                  <StatusBadge
                    tone={
                      r.status === 'approved' ? 'emerald' : r.status === 'rejected' ? 'rose' : 'amber'
                    }
                  >
                    {r.status === 'approved' ? '已批准' : r.status === 'rejected' ? '已驳回' : '待审核'}
                  </StatusBadge>
                </div>
                <div className="font-mono text-xs text-slate-500">
                  审核单 {r.id} · 文档 {r.document_id} · 版本 v{r.candidate_generation}
                  {r.reviewer_id ? ` · 审核人 ${r.reviewer_id}` : ''}
                </div>
              </div>
              {r.status === 'pending' && (
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void act(r.id, 'approve')}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" /> 批准升格
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void act(r.id, 'reject')}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-100"
                  >
                    <XCircle className="h-3.5 w-3.5" /> 驳回
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {hasMore && loadStatus !== 'error' && (
        <div className="flex justify-center pt-2">
          <button
            type="button"
            disabled={loadingMore}
            onClick={() => void loadMore()}
            className="rounded-lg border border-slate-200 bg-white px-4 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {loadingMore ? '加载中…' : '加载更多'}
          </button>
        </div>
      )}
    </div>
  );
}
