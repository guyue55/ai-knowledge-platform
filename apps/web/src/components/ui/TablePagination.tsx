import { ChevronLeft, ChevronRight } from 'lucide-react';
import { buildPageItems } from './paginationItems';

export interface TablePaginationProps {
  total: number;
  pageSize: number;
  offset: number;
  loading?: boolean;
  unit?: string;
  pageSizeOptions?: number[];
  onOffsetChange: (nextOffset: number) => void;
  onPageSizeChange: (nextSize: number) => void;
}

/** 固定在表格卡片底部的统一紧凑分页栏（含总条数、每页条数切换与页码直达）。 */
export function TablePagination({
  total,
  pageSize,
  offset,
  loading = false,
  unit = '条',
  pageSizeOptions = [10, 20, 50],
  onOffsetChange,
  onPageSizeChange,
}: TablePaginationProps) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const currentPage = Math.min(totalPages, Math.floor(offset / pageSize) + 1);
  const items = buildPageItems(currentPage, totalPages);

  return (
    <nav
      aria-label="分页导航"
      className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500"
    >
      <div className="flex items-center gap-2.5 tabular-nums">
        <span>
          共 <strong className="font-medium text-slate-700">{total}</strong> {unit}
        </span>
        <label className="inline-flex items-center gap-1.5 text-slate-500">
          <span className="sr-only">每页条数</span>
          <select
            aria-label="每页条数"
            disabled={loading}
            value={pageSize}
            onChange={(e) => onPageSizeChange(Number(e.target.value))}
            className="h-7 min-h-0 rounded-lg border border-slate-200 bg-white pl-2 text-xs text-slate-700"
          >
            {pageSizeOptions.map((size) => (
              <option key={size} value={size}>
                {size} {unit}/页
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="inline-flex items-center gap-1 tabular-nums">
        <button
          type="button"
          aria-label="上一页"
          disabled={loading || currentPage <= 1}
          onClick={() => onOffsetChange(Math.max(0, (currentPage - 2) * pageSize))}
          className="inline-flex h-7 items-center gap-0.5 rounded-lg border border-slate-200 px-2 text-slate-600 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">上一页</span>
        </button>

        {items.map((item, idx) =>
          item === 'ellipsis' ? (
            <span key={`e-${idx}`} className="px-1.5 text-slate-400" aria-hidden="true">
              …
            </span>
          ) : (
            <button
              key={item}
              type="button"
              disabled={loading}
              aria-current={item === currentPage ? 'page' : undefined}
              onClick={() => {
                if (item !== currentPage) onOffsetChange((item - 1) * pageSize);
              }}
              className={`h-7 min-w-7 rounded-lg px-2 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
                item === currentPage
                  ? 'bg-indigo-600 text-white shadow-2xs'
                  : 'border border-transparent text-slate-600 hover:border-slate-200 hover:bg-slate-50'
              }`}
            >
              {item}
            </button>
          ),
        )}

        <button
          type="button"
          aria-label="下一页"
          disabled={loading || currentPage >= totalPages}
          onClick={() => onOffsetChange(currentPage * pageSize)}
          className="inline-flex h-7 items-center gap-0.5 rounded-lg border border-slate-200 px-2 text-slate-600 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="hidden sm:inline">下一页</span>
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>
    </nav>
  );
}
