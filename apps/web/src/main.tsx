import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { AuthProvider, useAuth } from 'react-oidc-context';
import { oidcConfig } from './auth/oidcConfig';
import './index.css';

type TabKey = 'chat' | 'ingest' | 'review' | 'analytics';

const NAV_ITEMS: { key: TabKey; label: string; desc: string }[] = [
  { key: 'chat', label: 'AI 问答台', desc: '两段式 OpenFGA 权限过滤 + 强制原文引用溯源 + 低置信度拒答' },
  { key: 'ingest', label: '通用知识入库', desc: '源无关 /api/v1/ingest（raw/distill/auto + Presidio 脱敏 + discard 门禁）' },
  { key: 'review', label: '知识审核台', desc: '高影响或与 official 条目冲突的候选卡片 HITL 裁决队列' },
  { key: 'analytics', label: '确定性统计看板', desc: 'Cube (analytics schema + RLS) 与 SQLGlot 校验只读分析' },
];

function WorkspaceShell() {
  const auth = useAuth();
  const [activeTab, setActiveTab] = useState<TabKey>('chat');
  const current = NAV_ITEMS.find((i) => i.key === activeTab) ?? NAV_ITEMS[0];

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      <header className="h-14 border-b border-slate-200 bg-white px-6 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-xs font-bold text-white">
            KB
          </span>
          <span className="font-semibold tracking-tight">AI知识库</span>
          <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
            多租户私密隔离
          </span>
        </div>

        <div className="flex items-center gap-3 text-sm">
          {auth.isLoading ? (
            <span className="text-slate-500">正在检查登录态…</span>
          ) : auth.isAuthenticated ? (
            <>
              <span className="text-slate-600">{auth.user?.profile?.preferred_username || '已登录用户'}</span>
              <button
                type="button"
                onClick={() => void auth.signoutRedirect()}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100"
              >
                退出登录
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => void auth.signinRedirect()}
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              OIDC 登录
            </button>
          )}
        </div>
      </header>

      <div className="flex flex-1">
        <aside className="w-56 border-r border-slate-200 bg-white p-3 space-y-1">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => setActiveTab(item.key)}
              className={`w-full rounded-lg px-3 py-2 text-left text-sm transition ${
                activeTab === item.key
                  ? 'bg-slate-900 text-white font-medium'
                  : 'text-slate-700 hover:bg-slate-100'
              }`}
            >
              {item.label}
            </button>
          ))}
        </aside>

        <main className="flex-1 p-6">
          <div className="mx-auto max-w-4xl rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h1 className="text-lg font-semibold">{current.label}</h1>
            <p className="mt-1.5 text-sm text-slate-600">{current.desc}</p>
            {auth.error && (
              <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                OIDC 认证服务暂未连通（Phase 0 核心容器就绪后生效）：{auth.error.message}
              </div>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthProvider {...oidcConfig}>
      <WorkspaceShell />
    </AuthProvider>
  </StrictMode>
);
