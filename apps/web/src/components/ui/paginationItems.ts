export type PageItem = number | 'ellipsis';

/** 生成紧凑页码序列（最多约 7 个元素，首尾常驻，中间按当前页窗口折叠）。 */
export function buildPageItems(currentPage: number, totalPages: number): PageItem[] {
  if (totalPages <= 1) return [1];
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, i) => i + 1);
  }
  const page = Math.min(Math.max(1, currentPage), totalPages);
  const items: PageItem[] = [1];
  const start = Math.max(2, page - 1);
  const end = Math.min(totalPages - 1, page + 1);
  if (start > 2) items.push('ellipsis');
  for (let p = start; p <= end; p += 1) items.push(p);
  if (end < totalPages - 1) items.push('ellipsis');
  items.push(totalPages);
  return items;
}
