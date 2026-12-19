import { useEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { BarChart3, ShieldCheck } from 'lucide-react';
import { apiJson, type AnalyticsResponse } from '../../api/client';

type MetricType = 'by_product' | 'by_status' | 'by_authority';

export function AnalyticsPage({ token }: { token: string | undefined }) {
  const [metric, setMetric] = useState<MetricType>('by_product');
  const [data, setData] = useState<AnalyticsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const chartRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!token) return;
    setError(null);
    apiJson<AnalyticsResponse>('/api/v1/analytics/query', token, {
      method: 'POST',
      body: JSON.stringify({ metric }),
    })
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [metric, token]);

  useEffect(() => {
    if (!chartRef.current || !data) return;
    const chart = echarts.init(chartRef.current);
    const items = [...data.series].reverse();
    chart.setOption({
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      grid: { left: 16, right: 28, top: 12, bottom: 12, containLabel: true },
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

  return (
    <div className="space-y-5">
      {/* KPI 卡片 */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">当前租户知识总记录</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{data?.total_records ?? '—'}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">当前维度有效分组</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{data?.series.length ?? '—'}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">确定性 SQL 安全门禁</div>
          <div className="mt-1 inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700">
            <ShieldCheck className="h-4 w-4" />
            {data?.sql_validated ? 'SQLGlot 只读 AST 校验通过' : '等待查询'}
          </div>
        </div>
      </div>

      {/* ECharts v6 交互看板 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-base font-semibold text-slate-900">
            <BarChart3 className="h-4 w-4 text-indigo-600" />
            确定性统计分析（Apache ECharts v6 + DuckDB 2.0）
          </div>
          <div className="flex gap-1.5">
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
          </div>
        </div>

        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">{error}</div>
        )}

        <div ref={chartRef} className="h-96 w-full" />
      </section>
    </div>
  );
}
