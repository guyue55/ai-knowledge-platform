import { useEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { BarChart3, Download, ShieldCheck } from 'lucide-react';
import { apiJson, type AnalyticsResponse, type ProjectItem } from '../../api/client';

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
  const chartRef = useRef<HTMLDivElement | null>(null);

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
        data: items.map((s) => (s.label.length > 26 ? `${s.label.slice(0, 26)}…` : s.label)),
        axisLabel: { color: '#334155', fontSize: 12 },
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
        `"${s.label.replace(/"/g, '""')}"`,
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
          <div className="text-xs text-slate-500">当前范围知识总记录</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{data?.total_records ?? '—'}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">当前维度有效分组</div>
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
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700"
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
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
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
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40"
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
                    <td className="py-1.5 pr-3 text-slate-700">{s.label}</td>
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
    </div>
  );
}
