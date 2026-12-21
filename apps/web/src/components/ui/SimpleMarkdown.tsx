import type { ReactNode } from 'react';

interface SimpleMarkdownProps {
  content: string;
  onCitationClick?: (indexZeroBased: number) => void;
}

/** 轻量安全 Markdown 渲染器（纯 React 节点、零 dangerouslySetInnerHTML，支持内联可点击 [1] 引用徽章）。 */
export function SimpleMarkdown({ content, onCitationClick }: SimpleMarkdownProps) {
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  const blocks: ReactNode[] = [];
  let i = 0;

  const renderInline = (text: string, keyPrefix: string): ReactNode[] => {
    // 匹配 **粗体**、`行内代码`、[1] 引用标记
    const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g;
    const parts = text.split(tokenRe);
    return parts.map((part, idx) => {
      const key = `${keyPrefix}-${idx}`;
      if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
        return (
          <strong key={key} className="font-semibold text-slate-900">
            {renderInline(part.slice(2, -2), key)}
          </strong>
        );
      }
      if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
        return (
          <code
            key={key}
            className="rounded bg-slate-200/75 px-1.5 py-0.5 font-mono text-[12px] text-indigo-800"
          >
            {part.slice(1, -1)}
          </code>
        );
      }
      if (/^\[\d+\]$/.test(part)) {
        const num = Number.parseInt(part.slice(1, -1), 10);
        if (onCitationClick && num >= 1) {
          return (
            <button
              key={key}
              type="button"
              onClick={() => onCitationClick(num - 1)}
              className="mx-0.5 inline-flex items-center rounded bg-indigo-100 px-1.5 py-0.2 font-mono text-[11px] font-semibold text-indigo-700 hover:bg-indigo-200 transition align-baseline"
              title={`查看证据 ${part}`}
            >
              {part}
            </button>
          );
        }
      }
      return <span key={key}>{part}</span>;
    });
  };

  while (i < lines.length) {
    const line = lines[i];

    // 代码块 ```
    if (line.trim().startsWith('```')) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      i += 1;
      blocks.push(
        <pre
          key={`code-${i}`}
          className="my-2 overflow-x-auto rounded-xl bg-slate-900 p-3 font-mono text-xs text-slate-100 leading-relaxed"
        >
          <code>{codeLines.join('\n')}</code>
        </pre>
      );
      continue;
    }

    // Markdown 表格（| col1 | col2 | + | --- | --- |）
    if (
      line.trim().startsWith('|') &&
      i + 1 < lines.length &&
      /^\s*\|?(\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$/.test(lines[i + 1])
    ) {
      const parseRow = (r: string) =>
        r
          .trim()
          .replace(/^\|/, '')
          .replace(/\|$/, '')
          .split('|')
          .map((cell) => cell.trim());
      const headers = parseRow(line);
      const start = i;
      i += 2;
      const bodyRows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        bodyRows.push(parseRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <div key={`tbl-${start}`} className="my-2 overflow-x-auto rounded-xl border border-slate-200">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-100/80 text-slate-700">
              <tr>
                {headers.map((h, idx) => (
                  <th key={`th-${start}-${idx}`} className="px-3 py-2 font-semibold border-b border-slate-200">
                    {renderInline(h, `th-${start}-${idx}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {bodyRows.map((row, rIdx) => (
                <tr key={`tr-${start}-${rIdx}`} className="hover:bg-slate-50/60">
                  {headers.map((_, cIdx) => (
                    <td key={`td-${start}-${rIdx}-${cIdx}`} className="px-3 py-1.5 text-slate-700">
                      {renderInline(row[cIdx] ?? '', `td-${start}-${rIdx}-${cIdx}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // 标题
    const hMatch = /^(#{1,3})\s+(.+)$/.exec(line);
    if (hMatch) {
      const level = hMatch[1].length;
      const cls =
        level === 1
          ? 'mt-3 mb-1.5 text-base font-bold text-slate-900'
          : level === 2
            ? 'mt-2.5 mb-1 text-sm font-semibold text-slate-900'
            : 'mt-2 mb-1 text-xs font-semibold text-slate-800';
      blocks.push(
        <div key={`h-${i}`} className={cls}>
          {renderInline(hMatch[2], `h-${i}`)}
        </div>
      );
      i += 1;
      continue;
    }

    // 无序列表
    if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = [];
      const start = i;
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${start}`} className="my-1.5 list-disc pl-5 space-y-1">
          {items.map((item, idx) => (
            <li key={`li-${start}-${idx}`} className="leading-relaxed">
              {renderInline(item, `li-${start}-${idx}`)}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // 有序列表（保留原始起始编号，避免子列表/空行打断后重复从 1. 开始）
    const olFirst = /^\s*(\d+)\.\s+/.exec(line);
    if (olFirst) {
      const startNum = Number.parseInt(olFirst[1], 10);
      const items: string[] = [];
      const start = i;
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ol
          key={`ol-${start}`}
          start={startNum > 1 ? startNum : undefined}
          className="my-1.5 list-decimal pl-5 space-y-1"
        >
          {items.map((item, idx) => (
            <li key={`oli-${start}-${idx}`} className="leading-relaxed">
              {renderInline(item, `oli-${start}-${idx}`)}
            </li>
          ))}
        </ol>
      );
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    blocks.push(
      <p key={`p-${i}`} className="my-1 leading-relaxed">
        {renderInline(line, `p-${i}`)}
      </p>
    );
    i += 1;
  }

  return <div className="space-y-0.5 text-sm">{blocks}</div>;
}
