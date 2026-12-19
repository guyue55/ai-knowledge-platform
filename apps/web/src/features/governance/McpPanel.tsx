import { useEffect, useState } from 'react';
import { Check, Copy, Plug } from 'lucide-react';

interface ServerCard {
  name: string;
  version: string;
  description: string;
  endpoint: string;
  tools: string[];
  auth: { type: string; issuer: string; protected_resource: string };
}

export function McpPanel() {
  const [card, setCard] = useState<ServerCard | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void fetch('/.well-known/mcp/server-card.json', { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data: ServerCard | null) => {
        if (!controller.signal.aborted && data) setCard(data);
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  const endpoint = card?.endpoint || `${window.location.origin}/mcp`;
  const mcpJson = JSON.stringify(
    {
      mcpServers: {
        'ai-knowledge': {
          url: endpoint,
          headers: { Authorization: 'Bearer <YOUR_OIDC_ACCESS_TOKEN>' },
        },
      },
    },
    null,
    2
  );

  const copyText = (key: string, text: string) => {
    void navigator.clipboard?.writeText(text);
    setCopied(key);
    window.setTimeout(() => setCopied((prev) => (prev === key ? null : prev)), 1500);
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div>
        <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
          <Plug className="h-4 w-4 text-indigo-600" />
          MCP 外部客户端接入
        </h2>
        <p className="mt-0.5 text-xs text-slate-500">
          通过标准 Streamable HTTP JSON-RPC 2.0 接入 Cursor、Claude Desktop、VS Code 等外部 Agent，严格复用当前用户权限隔离。
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 text-xs">
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-1">
          <div className="text-[11px] font-medium text-slate-500">MCP 服务端点</div>
          <div className="flex items-center justify-between gap-2">
            <code className="truncate font-mono text-slate-800">{endpoint}</code>
            <button
              type="button"
              onClick={() => copyText('ep', endpoint)}
              className="shrink-0 inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
            >
              {copied === 'ep' ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
              复制
            </button>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-1">
          <div className="text-[11px] font-medium text-slate-500">OAuth 资源发现</div>
          <code className="block truncate font-mono text-slate-700">
            {card?.auth?.protected_resource || `${window.location.origin}/.well-known/oauth-protected-resource`}
          </code>
        </div>
      </div>

      <div className="space-y-1.5">
        <div className="text-xs font-medium text-slate-700">已开放的只读工具（v{card?.version || '0.2.0'}）</div>
        <div className="flex flex-wrap gap-1.5">
          {(card?.tools || ['search_knowledge', 'list_projects', 'get_document', 'query_analytics']).map((tool) => (
            <span key={tool} className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-mono text-[11px] font-medium text-indigo-700">
              {tool}
            </span>
          ))}
        </div>
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-slate-700">客户端配置示例（mcp.json）</span>
          <button
            type="button"
            onClick={() => copyText('json', mcpJson)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
          >
            {copied === 'json' ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
            复制配置
          </button>
        </div>
        <pre className="overflow-x-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] leading-relaxed text-slate-100">
          {mcpJson}
        </pre>
      </div>
    </section>
  );
}
