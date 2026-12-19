import { useState } from 'react';
import {
  BarChart3,
  BookMarked,
  Database,
  LogIn,
  LogOut,
  MessageSquare,
  Shield,
  ShieldCheck,
} from 'lucide-react';
import { useAuth } from 'react-oidc-context';
import { AnalyticsPage } from '../features/analytics/AnalyticsPage';
import { ChatPage } from '../features/chat/ChatPage';
import { GovernancePage } from '../features/governance/GovernancePage';
import { KnowledgePage } from '../features/knowledge/KnowledgePage';
import { ReviewPage } from '../features/review/ReviewPage';
import { WikiPage } from '../features/wiki/WikiPage';

type TabKey = 'chat' | 'knowledge' | 'wiki' | 'review' | 'analytics' | 'governance';

const NAV_ITEMS: { key: TabKey; label: string; icon: typeof MessageSquare }[] = [
  { key: 'chat', label: 'AI 问答台', icon: MessageSquare },
  { key: 'knowledge', label: '知识沉淀与管理', icon: Database },
  { key: 'wiki', label: '在线 Wiki', icon: BookMarked },
  { key: 'review', label: '知识审核台', icon: ShieldCheck },
  { key: 'analytics', label: '确定性统计看板', icon: BarChart3 },
  { key: 'governance', label: '权限与成员治理', icon: Shield },
];

export function AppShell() {
  const auth = useAuth();
  const [activeTab, setActiveTab] = useState<TabKey>('chat');
  const token = auth.user?.access_token;
  const tenantId = (auth.user?.profile as Record<string, unknown> | undefined)?.tenant_id;

  return (
    <div className="min-h-screen bg-slate-100/70 text-slate-900 flex flex-col">
      <header className="sticky top-0 z-10 h-14 border-b border-slate-200 bg-white/95 backdrop-blur px-5 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-slate-900 text-xs font-bold text-white shadow-sm">
            KB
          </span>
          <span className="font-semibold tracking-tight text-slate-900">AI知识库</span>
          <span className="hidden sm:inline-flex items-center rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-200/70">
            PG17 RLS · OpenFGA 私密隔离
          </span>
        </div>

        <div className="flex items-center gap-3 text-sm">
          {auth.isLoading ? (
            <span className="text-xs text-slate-400">正在检查登录态…</span>
          ) : auth.isAuthenticated ? (
            <>
              {typeof tenantId === 'string' && tenantId && (
                <span className="rounded-lg bg-indigo-50 px-2.5 py-1 font-mono text-[11px] font-medium text-indigo-700">
                  {tenantId}
                </span>
              )}
              <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                {auth.user?.profile?.preferred_username || '已登录用户'}
              </span>
              <button
                type="button"
                onClick={() => void auth.signoutRedirect()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <LogOut className="h-3.5 w-3.5" />
                退出登录
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => void auth.signinRedirect()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              <LogIn className="h-3.5 w-3.5" />
              OIDC 登录
            </button>
          )}
        </div>
      </header>

      <div className="flex flex-1">
        <aside className="w-56 shrink-0 border-r border-slate-200 bg-white p-3 space-y-1">
          {NAV_ITEMS.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              type="button"
              onClick={() => setActiveTab(key)}
              className={`w-full flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm transition ${
                activeTab === key
                  ? 'bg-slate-900 text-white font-medium shadow-sm'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`}
            >
              <Icon className="h-4 w-4" />
              {label}
            </button>
          ))}
        </aside>

        <main className="flex-1 p-5 overflow-x-hidden">
          <div className="mx-auto max-w-6xl">
            {auth.error && (
              <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                OIDC 状态提示：{auth.error.message}
              </div>
            )}
            {activeTab === 'chat' && <ChatPage token={token} />}
            {activeTab === 'knowledge' && <KnowledgePage token={token} />}
            {activeTab === 'wiki' && <WikiPage token={token} />}
            {activeTab === 'review' && <ReviewPage token={token} />}
            {activeTab === 'analytics' && <AnalyticsPage token={token} />}
            {activeTab === 'governance' && <GovernancePage token={token} />}
          </div>
        </main>
      </div>
    </div>
  );
}
