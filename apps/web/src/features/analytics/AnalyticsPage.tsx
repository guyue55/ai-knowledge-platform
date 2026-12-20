import { useEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { BarChart3, Download, ShieldCheck } from 'lucide-react';
import { apiJson, type AnalyticsResponse, type ProjectItem } from '../../api/client';
import { formatAnalyticsLabel } from '../../api/documentLabels';

type MetricType = 'by_product' | 'by_status' | 'by_authority';

export function AnalyticsPage({ token }: { token: string | undefined }) {
  const [metric, setMetric] = useState<MetricType>('by_product');
  const [projectId, setProjectId] = useState('');
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [result, setResult] = useState<{ token: string; projectId: string; response: AnalyticsResponse }>();
  // 指标、知识库或身份改变时立即屏蔽旧数据，图表、表格和导出使用同一份响应。
  const data =
    result?.token === token && result?.projectId === projectId && result?.response.metric === metric
      ? result.response
      : null;
  const [error, setError] = useState<string | null>(null);
  const [feedbackScope, setFeedbackScope] = useState<'mine' | 'all'>('mine');
  const [feedbackVote, setFeedbackVote] = useState<'all' | 'down'>('all');
  const [feedbackError, setFeedbackError] = useState('');
  const [feedback, setFeedback] = useState<{
    up_count: number;
    down_count: number;
    items: { id: string; trace_id: string; user_id?: string; vote: 'up' | 'down'; comment: string; created_at: string | null }[];
  } | null>(null);
  const chartRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!token) {
      setFeedback(null);
      return;
    }
    const controller = new AbortController();
    setFeedbackError('');
    const url =
      feedbackScope === 'all'
        ? `/api/v1/governance/feedback-summary?vote=${feedbackVote}&limit=30`
        : '/api/v1/feedback/summary?limit=15';
    void apiJson<{
      up_count: number;
      down_count: number;
      items: { id: string; trace_id: string; user_id?: string; vote: 'up' | 'down'; comment: string; created_at: string | null }[];
    }>(url, token, { signal: controller.signal })
      .then((res) => { if (!controller.signal.aborted) setFeedback(res); })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setFeedback(null);
        setFeedbackError(
          feedbackScope === 'all' && err instanceof Error && err.message.includes('403')
            ? '仅空间管理员可查看全空间问答反馈汇总。'
            : '反馈记录加载失败。',
        );
      });
    return () => controller.abort();
  }, [token, feedbackScope, feedbackVote]);

  useEffect(() => {
    if (!token) {
      setProjects([]);
      setProjectId('');
      return;
    }
    const controller = new AbortController();
    void apiJson<{ projects: ProjectItem[] }>('/api/v1/workspace/projects', token, {
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) setProjects(res.projects);
      })
      .catch(() => {
        if (!controller.signal.aborted) setProjects([]);
      });
    return () => controller.abort();
  }, [token]);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    setError(null);
    setResult(undefined);
    void apiJson<AnalyticsResponse>('/api/v1/analytics/query', token, {
      method: 'POST',
      signal: controller.signal,
      body: JSON.stringify({ metric, ...(projectId ? { project_id: projectId } : {}) }),
    }).then((response) => {
      if (controller.signal.aborted) return;
      if (response.metric !== metric) {
        setError('返回的指标与当前选择不一致，请重新查询。');
        return;
      }
      setResult({ token, projectId, response });
    }).catch(() => {
      if (!controller.signal.aborted) setError('统计查询失败，请切换指标后重试。');
    });
    return () => controller.abort();
  }, [metric, projectId, token]);

  useEffect(() => {
    if (!chartRef.current || !data) return;
    const chart = echarts.init(chartRef.current);
    const items = [...data.series].reverse();
    const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    chart.setOption({
      animation: !reduceMotion,
      animationDuration: 240,
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      grid: { left: 16, right: 44, top: 12, bottom: 12, containLabel: true },
      xAxis: { type: 'value', splitLine: { lineStyle: { color: '#f1f5f9' } } },
      yAxis: {
        type: 'category',
        data: items.map((s) => formatAnalyticsLabel(data.metric, s.label)),
        axisLabel: {
          color: '#334155',
          fontSize: 12,
          formatter: (text: string) =>
            text.length > 28 ? `${text.slice(0, 14)}…${text.slice(-12)}` : text,
        },
      },
      series: [
        {
          type: 'bar',
          data: items.map((s) => s.count),
          barMaxWidth: 22,
          itemStyle: { color: '#1e293b', borderRadius: [0, 6, 6, 0] },
          label: { show: true, position: 'right', color: '#475569', fontSize: 11 },
        },
      ],
    });
    const onResize = () => chart.resize();
    window.addEventListener('resize', onResize);
    return () => {
      window.removeEventListener('resize', onResize);
      chart.dispose();
    };
  }, [data]);

  const exportCsv = () => {
    if (!data) return;
    const rows = [
      ['维度', '数量', '占比'],
      ...data.series.map((s) => [
        `"${formatAnalyticsLabel(data.metric, s.label).replace(/"/g, '""')}"`,
        String(s.count),
        data.total_records ? `${((s.count / data.total_records) * 100).toFixed(1)}%` : '0%',
      ]),
    ];
    const blob = new Blob([`\ufeff${rows.map((r) => r.join(',')).join('\n')}`], {
      type: 'text/csv;charset=utf-8;',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `analytics-${data.metric}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      {/* KPI 卡片 */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">
            {metric === 'by_status' ? '当前范围入库状态记录（含已忽略/已删除）' : '当前范围有效知识总数'}
          </div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{data?.total_records ?? '—'}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">当前维度有效分组（图表与明细展示 Top 15）</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{data?.series.length ?? '—'}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">统计查询安全校验</div>
          <div className="mt-1 inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700">
            <ShieldCheck className="h-4 w-4" />
            {data?.sql_validated ? '只读范围校验已通过' : '等待查询'}
          </div>
        </div>
      </div>

      {/* ECharts v6 交互看板 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-base font-semibold text-slate-900">
            <BarChart3 className="h-4 w-4 text-indigo-600" />
            知识统计看板
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="筛选知识库范围"
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
            >
              <option value="">全部可见知识库</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
            {(
              [
                ['by_product', '按产品模块分布'],
                ['by_status', '按入库状态分布'],
                ['by_authority', '按权威层级分布'],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                  aria-pressed={metric === k}
                onClick={() => setMetric(k)}
                className={`h-8 rounded-lg px-3 text-xs font-medium transition ${
                  metric === k
                    ? 'bg-slate-900 text-white'
                    : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                }`}
              >
                {label}
              </button>
            ))}
            <button
              type="button"
              disabled={!data || data.series.length === 0}
              onClick={exportCsv}
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40"
            >
              <Download className="h-3.5 w-3.5" /> CSV
            </button>
          </div>
        </div>

        {error && (
          <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">{error}</div>
        )}

        {!data && !error && <p role="status" className="text-sm text-slate-500">正在查询统计…</p>}
        {data && !data.series.length && <p className="text-sm text-slate-500">当前指标暂无记录。</p>}
        <div ref={chartRef} className={data?.series.length ? 'h-96 w-full' : 'hidden'} />

        {data && data.series.length > 0 && (
          <div className="overflow-x-auto border-t border-slate-100 pt-3">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="text-slate-500">
                  <th className="py-1.5 pr-3 font-medium">分组名称</th>
                  <th className="py-1.5 px-3 text-right font-medium">记录数</th>
                  <th className="py-1.5 pl-3 text-right font-medium">占比</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.series.map((s) => (
                  <tr key={s.label}>
                    <td className="py-1.5 pr-3 text-slate-700">{formatAnalyticsLabel(data.metric, s.label)}</td>
                    <td className="py-1.5 px-3 text-right font-mono font-medium text-slate-900">{s.count}</td>
                    <td className="py-1.5 pl-3 text-right font-mono text-slate-500">
                      {data.total_records ? `${((s.count / data.total_records) * 100).toFixed(1)}%` : '0%'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              {feedbackScope === 'all' ? '全空间问答反馈汇总' : '我的问答反馈记录'}
            </h2>
            <p className="text-xs text-slate-500">
              {feedbackScope === 'all'
                ? '管理员可筛选「需改进」记录，快速定位待补充的知识盲区'
                : '展示当前登录用户在当前空间提交的点赞/点踩记录'}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              aria-label="切换反馈范围"
              value={feedbackScope}
              onChange={(e) => setFeedbackScope(e.target.value as 'mine' | 'all')}
              className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
            >
              <option value="mine">我的反馈</option>
              <option value="all">全空间（管理员）</option>
            </select>
            {feedbackScope === 'all' && (
              <select
                aria-label="筛选反馈结果"
                value={feedbackVote}
                onChange={(e) => setFeedbackVote(e.target.value as 'all' | 'down')}
                className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
              >
                <option value="all">全部评价</option>
                <option value="down">仅看需改进</option>
              </select>
            )}
            {feedback && (
              <>
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 font-medium text-emerald-700">
                  有帮助 {feedback.up_count}
                </span>
                <span className="rounded-full bg-rose-50 px-2.5 py-0.5 font-medium text-rose-700">
                  需改进 {feedback.down_count}
                </span>
              </>
            )}
          </div>
        </div>
        {feedbackError ? (
          <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            {feedbackError}
          </div>
        ) : !feedback || feedback.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 py-5 text-center text-xs text-slate-400">
            暂无匹配的问答反馈记录
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-100 text-slate-500">
                  <th className="py-1.5 pr-3 font-medium">结果</th>
                  {feedbackScope === 'all' && <th className="py-1.5 px-3 font-medium">提交人</th>}
                  <th className="py-1.5 px-3 font-medium">追踪 ID</th>
                  <th className="py-1.5 px-3 font-medium">备注</th>
                  <th className="py-1.5 pl-3 text-right font-medium">时间</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {feedback.items.map((item) => (
                  <tr key={item.id}>
                    <td className="py-2 pr-3">
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        item.vote === 'up' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                      }`}>{item.vote === 'up' ? '有帮助' : '需改进'}</span>
                    </td>
                    {feedbackScope === 'all' && (
                      <td className="py-2 px-3 font-mono text-[11px] text-slate-600">{item.user_id || '—'}</td>
                    )}
                    <td className="py-2 px-3 font-mono text-[11px] text-slate-500">{item.trace_id}</td>
                    <td className="py-2 px-3 text-slate-700">{item.comment || '—'}</td>
                    <td className="py-2 pl-3 text-right font-mono text-[11px] text-slate-400">
                      {item.created_at ? item.created_at.replace('T', ' ').slice(0, 19) : '—'}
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
