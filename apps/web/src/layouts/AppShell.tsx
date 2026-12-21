import { useEffect, useRef, useState } from 'react';
import { formatAuthorityTier } from '../api/documentLabels';
import {
  BarChart3,
  BookMarked,
  ChevronDown,
  Cpu,
  Database,
  FileText,
  LogIn,
  LogOut,
  Menu,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Shield,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { hasAuthParams, useAuth } from 'react-oidc-context';
import {
  clearExplicitLogout,
  markAutoSigninAttempt,
  markExplicitLogout,
  shouldAutoRedirectToLogin,
} from '../auth/autoSigninGuard';
import { apiJson, registerTokenRefresher, type DocumentItem } from '../api/client';
import { AnalyticsPage } from '../features/analytics/AnalyticsPage';
import { ChatPage } from '../features/chat/ChatPage';
import { GovernancePage } from '../features/governance/GovernancePage';
import { KnowledgePage } from '../features/knowledge/KnowledgePage';
import { ModelsPage } from '../features/models/ModelsPage';
import { ReviewPage } from '../features/review/ReviewPage';
import { WikiPage } from '../features/wiki/WikiPage';

import { WorkspaceDocumentLink } from '../components/ui/WorkspaceDocumentLink';
import { readWorkspaceLocation, workspaceHref, type WorkspaceView } from './workspaceLocation';

type NavGroup = {
  title: string;
  items: { key: WorkspaceView; label: string; icon: typeof MessageSquare }[];
};

const NAV_GROUPS: NavGroup[] = [
  {
    title: '日常工作',
    items: [
      { key: 'chat', label: 'AI 问答台', icon: MessageSquare },
      { key: 'knowledge', label: '知识库', icon: Database },
    ],
  },
  {
    title: '质量与洞察',
    items: [
      { key: 'review', label: '知识审核', icon: ShieldCheck },
      { key: 'analytics', label: '统计看板', icon: BarChart3 },
    ],
  },
  {
    title: '空间管理',
    items: [
      { key: 'governance', label: '成员与权限', icon: Shield },
      { key: 'models', label: '模型配置', icon: Cpu },
    ],
  },
];

const NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);

function isNavItemActive(itemKey: WorkspaceView, activeTab: WorkspaceView): boolean {
  if (itemKey === 'knowledge') {
    return activeTab === 'knowledge' || activeTab === 'wiki';
  }
  return itemKey === activeTab;
}

export function AppShell() {
  const auth = useAuth();
  const [location, setLocation] = useState(() => readWorkspaceLocation(window.location.search));
  const activeTab = location.view;

  useEffect(() => {
    const syncLocation = () => setLocation(readWorkspaceLocation(window.location.search));
    window.addEventListener('popstate', syncLocation);
    return () => window.removeEventListener('popstate', syncLocation);
  }, []);

  function navigate(view: WorkspaceView, documentId?: string, chunkId?: string) {
    const target = { view, documentId, chunkId };
    const href = workspaceHref(target);
    if (href !== window.location.pathname + window.location.search) {
      window.history.pushState(null, '', href);
    }
    setLocation(target);
  }

  const hasTriedAutoSignin = useRef(false);
  const signIn = () => {
    clearExplicitLogout(window.sessionStorage);
    void auth.signinRedirect({ state: window.location.search });
  };
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return window.localStorage.getItem('ai_kb_sidebar_collapsed_v1') === '1';
    } catch {
      return false;
    }
  });
  const toggleSidebar = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem('ai_kb_sidebar_collapsed_v1', next ? '1' : '0');
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const userMenuRef = useRef<HTMLDivElement | null>(null);
  const [cmdOpen, setCmdOpen] = useState(false);
  const commandDialog = useRef<HTMLDialogElement>(null);
  const [cmdQuery, setCmdQuery] = useState('');
  const [cmdDocs, setCmdDocs] = useState<DocumentItem[]>([]);
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  const [pendingDraft, setPendingDraft] = useState<{ title: string; content: string } | null>(null);

  const token = auth.user?.access_token;
  const tenantId = (auth.user?.profile as Record<string, unknown> | undefined)?.tenant_id;
  const userScope = auth.user?.profile?.sub
    ? `${typeof tenantId === 'string' && tenantId ? tenantId : 'default'}:${auth.user.profile.sub}`
    : undefined;

  const [identity, setIdentity] = useState<{ token: string; workspace_name: string | null; role: 'admin' | 'member' | null }>();
  const [sessionExpired, setSessionExpired] = useState(false);
  const currentIdentity = identity && identity.token === token ? identity : undefined;
  const displayName = auth.user?.profile?.name || auth.user?.profile?.preferred_username || '已登录用户';

  useEffect(() => {
    if (auth.isAuthenticated) {
      hasTriedAutoSignin.current = false;
      clearExplicitLogout(window.sessionStorage);
      return;
    }
    if (
      shouldAutoRedirectToLogin(
        {
          isProtectedRoute: activeTab !== 'chat',
          hasAuthCallbackParams: hasAuthParams(),
          isAuthenticated: auth.isAuthenticated,
          isLoading: auth.isLoading,
          hasActiveNavigator: Boolean(auth.activeNavigator),
          hasError: Boolean(auth.error),
          hasAttemptedInMount: hasTriedAutoSignin.current,
        },
        window.sessionStorage,
      )
    ) {
      hasTriedAutoSignin.current = true;
      markAutoSigninAttempt(window.sessionStorage);
      void auth.signinRedirect({ state: window.location.search });
    }
  }, [auth, activeTab]);

  const authRef = useRef(auth);
  authRef.current = auth;

  useEffect(() => {
    registerTokenRefresher(async () => {
      const renewed = await authRef.current.signinSilent();
      if (renewed?.access_token) {
        setSessionExpired(false);
        return renewed.access_token;
      }
      return null;
    });
    const onUnauthorized = () => setSessionExpired(true);
    window.addEventListener('ai-kb:unauthorized', onUnauthorized);
    const offExpired = auth.events.addAccessTokenExpired(onUnauthorized);
    const offRenewErr = auth.events.addSilentRenewError(onUnauthorized);
    return () => {
      registerTokenRefresher(null);
      window.removeEventListener('ai-kb:unauthorized', onUnauthorized);
      offExpired();
      offRenewErr();
    };
  }, [auth.events]);

  useEffect(() => {
    setSessionExpired(false);
  }, [token]);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    void apiJson<{ workspace_name: string | null; role: 'admin' | 'member' | null }>(
      '/api/v1/workspace/identity', token, { signal: controller.signal }
    ).then((result) => {
      if (!controller.signal.aborted) setIdentity({ token, ...result });
    }).catch(() => {
      if (!controller.signal.aborted) setIdentity(undefined);
    });
    return () => controller.abort();
  }, [token]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((prev) => !prev);
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'b') {
        e.preventDefault();
        toggleSidebar();
      } else if (e.key === 'Escape') {
        setCmdOpen(false);
        setUserMenuOpen(false);
      }
    };
    const onPointerDown = (e: MouseEvent) => {
      if (userMenuRef.current && !userMenuRef.current.contains(e.target as Node)) {
        setUserMenuOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('mousedown', onPointerDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('mousedown', onPointerDown);
    };
  }, []);

  useEffect(() => {
    if (!cmdOpen) return;
    const dialog = commandDialog.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, [cmdOpen]);

  useEffect(() => {
    setCmdDocs([]);
    if (!cmdOpen || !token) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      void apiJson<{ documents: DocumentItem[] }>(
        `/api/v1/workspace/documents?q=${encodeURIComponent(cmdQuery)}&limit=8`,
        token,
        { signal: controller.signal }
      )
        .then((res) => { if (!controller.signal.aborted) setCmdDocs(res.documents); })
        .catch(() => { if (!controller.signal.aborted) setCmdDocs([]); });
    }, 120);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [cmdOpen, cmdQuery, token]);

  return (
    <div className="min-h-screen bg-slate-100/70 text-slate-900 flex flex-col">
      <header className="sticky top-0 z-10 h-14 border-b border-slate-200 bg-white/95 backdrop-blur px-5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            aria-label="展开导航菜单"
            onClick={() => setMobileNavOpen((prev) => !prev)}
            className="md:hidden rounded-lg p-1.5 text-slate-600 hover:bg-slate-100"
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-slate-900 text-xs font-bold text-white shadow-sm">
            KB
          </span>
          <span className="font-semibold tracking-tight text-slate-900">AI知识库</span>

        </div>

        <button
          type="button"
          onClick={() => setCmdOpen(true)}
          className="hidden md:flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/80 px-3 py-1.5 text-xs text-slate-500 hover:border-slate-300 hover:bg-slate-100/80 transition min-w-[240px] justify-between"
        >
          <span className="inline-flex items-center gap-1.5">
            <Search className="h-3.5 w-3.5" /> 快速检索文档、切页或提问…
          </span>
          <kbd className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-400 ring-1 ring-slate-200">
            ⌘K
          </kbd>
        </button>

        <div className="flex items-center gap-2.5 text-sm">
          {auth.isLoading ? (
            <span className="text-xs text-slate-400">正在检查登录态…</span>
          ) : auth.isAuthenticated ? (
            <div ref={userMenuRef} className="relative">
              <button
                type="button"
                aria-expanded={userMenuOpen}
                onClick={() => setUserMenuOpen((prev) => !prev)}
                className={`inline-flex items-center gap-2 rounded-full py-1 pl-1 pr-2 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 ${
                  userMenuOpen ? 'bg-slate-100' : ''
                }`}
              >
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-slate-900 text-[11px] font-semibold text-white uppercase">
                  {(displayName || 'U').slice(0, 1)}
                </span>
                <span className="hidden sm:inline max-w-[120px] truncate text-slate-800">
                  {displayName}
                </span>
                <ChevronDown
                  className={`h-3.5 w-3.5 text-slate-400 transition-transform duration-150 ${
                    userMenuOpen ? 'rotate-180' : ''
                  }`}
                />
              </button>
              {userMenuOpen && (
                <div className="absolute right-0 z-30 mt-2 w-56 overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-lg shadow-slate-900/5">
                  <div className="border-b border-slate-100 px-3.5 py-2.5">
                    <div className="truncate text-xs font-semibold text-slate-900">{displayName}</div>
                    <div className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-500">
                      <span className="truncate">{currentIdentity?.workspace_name || '当前空间'}</span>
                      <span className="text-slate-300">·</span>
                      <span className="shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                        {currentIdentity?.role === 'admin'
                          ? '空间管理员'
                          : currentIdentity?.role === 'member'
                            ? '空间成员'
                            : '角色待确认'}
                      </span>
                    </div>
                  </div>
                  <div className="p-1 space-y-0.5">
                    <button
                      type="button"
                      onClick={() => {
                        setUserMenuOpen(false);
                        navigate('governance');
                      }}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs text-slate-700 transition-colors hover:bg-slate-100"
                    >
                      <Shield className="h-3.5 w-3.5 text-slate-400" />
                      成员与权限
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setUserMenuOpen(false);
                        navigate('models');
                      }}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs text-slate-700 transition-colors hover:bg-slate-100"
                    >
                      <Cpu className="h-3.5 w-3.5 text-slate-400" />
                      模型配置
                    </button>
                    <a
                      href={`${window.location.origin}/auth/realms/ai-kb/account/`}
                      target="_blank"
                      rel="noreferrer"
                      onClick={() => setUserMenuOpen(false)}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs text-slate-700 transition-colors hover:bg-slate-100"
                    >
                      <Shield className="h-3.5 w-3.5 text-slate-400" />
                      账号安全与改密
                    </a>
                  </div>
                  <div className="border-t border-slate-100 p-1">
                    <button
                      type="button"
                      onClick={() => {
                        setUserMenuOpen(false);
                        markExplicitLogout(window.sessionStorage);
                        try {
                          Object.keys(sessionStorage)
                            .filter((k) => k.startsWith('ai_kb_chat_turns_v1'))
                            .forEach((k) => sessionStorage.removeItem(k));
                        } catch {
                          // ignore
                        }
                        void auth.signoutRedirect();
                      }}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-rose-600 transition-colors hover:bg-rose-50"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      退出登录
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <button
              type="button"
              onClick={signIn}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              <LogIn className="h-3.5 w-3.5" />
              登录
            </button>
          )}
        </div>
      </header>

      <div className="flex flex-1 relative">
        <aside
          className={`hidden md:flex sticky top-14 h-[calc(100vh-3.5rem)] shrink-0 flex-col overflow-x-hidden border-r border-slate-200/80 bg-white px-2.5 py-3 transition-[width] duration-200 ease-out ${
            sidebarCollapsed ? 'w-[56px]' : 'w-[224px]'
          }`}
        >
          <div className="mb-2 flex h-8 items-center justify-between pl-2.5 pr-1">
            <span
              className={`whitespace-nowrap text-[11px] font-medium tracking-wide text-slate-400 transition-opacity duration-150 ${
                sidebarCollapsed ? 'w-0 overflow-hidden opacity-0' : 'opacity-100'
              }`}
            >
              功能导航
            </span>
            <button
              type="button"
              aria-label={sidebarCollapsed ? '展开左侧菜单' : '收起左侧菜单'}
              title={sidebarCollapsed ? '展开侧栏 (⌘B / Ctrl+B)' : '收起侧栏 (⌘B / Ctrl+B)'}
              onClick={toggleSidebar}
              className="shrink-0 rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-800"
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <PanelLeftClose className="h-4 w-4" />
              )}
            </button>
          </div>
          <nav className="flex-1 overflow-y-auto overflow-x-hidden space-y-3">
            {NAV_GROUPS.map((group) => (
              <div key={group.title} className="space-y-1">
                <div className="relative flex h-5 items-center px-2.5">
                  <span
                    className={`whitespace-nowrap text-[11px] font-medium tracking-wide text-slate-400 transition-opacity duration-150 ${
                      sidebarCollapsed ? 'opacity-0 pointer-events-none' : 'opacity-100'
                    }`}
                  >
                    {group.title}
                  </span>
                  <span
                    className={`absolute left-2 right-2 h-px bg-slate-100 transition-opacity duration-150 ${
                      sidebarCollapsed ? 'opacity-100' : 'opacity-0 pointer-events-none'
                    }`}
                  />
                </div>
                {group.items.map(({ key, label, icon: Icon }) => {
                  const active = isNavItemActive(key, activeTab);
                  return (
                    <button
                      key={key}
                      type="button"
                      title={sidebarCollapsed ? label : undefined}
                      onClick={() => navigate(key)}
                      className={`flex h-9 w-full items-center gap-2.5 overflow-hidden rounded-xl px-2.5 text-left text-[13px] transition-colors ${
                        active
                          ? 'bg-indigo-50 text-indigo-700 font-medium'
                          : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      <span
                        className={`whitespace-nowrap transition-opacity duration-150 ${
                          sidebarCollapsed ? 'opacity-0 pointer-events-none' : 'opacity-100'
                        }`}
                      >
                        {label}
                      </span>
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
        </aside>

        {mobileNavOpen && (
          <div
            className="fixed inset-0 z-40 bg-slate-900/40 md:hidden"
            onClick={() => setMobileNavOpen(false)}
          >
            <aside
              className="h-full w-64 bg-white p-3 space-y-1 shadow-xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between px-2 py-2 mb-2 border-b border-slate-100">
                <span className="text-sm font-semibold text-slate-900">导航菜单</span>
                <button
                  type="button"
                  onClick={() => setMobileNavOpen(false)}
                  className="rounded-md p-1 text-slate-400 hover:bg-slate-100"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              {NAV_ITEMS.map(({ key, label, icon: Icon }) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => {
                    navigate(key);
                    setMobileNavOpen(false);
                  }}
                  className={`w-full flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm transition ${
                    isNavItemActive(key, activeTab)
                      ? 'bg-slate-900 text-white font-medium shadow-sm'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </button>
              ))}
            </aside>
          </div>
        )}

        <main className="flex-1 p-4 md:p-6 overflow-x-hidden">
          <div className="mx-auto max-w-[1440px]">
            {auth.error && (
              <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                登录状态提示：{auth.error.message}
              </div>
            )}
            {token && sessionExpired && (
              <div
                role="alert"
                className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900"
              >
                <span>登录状态已过期或校验失败（接口返回 401），请重新登录以恢复文档与知识库加载。</span>
                <button
                  type="button"
                  onClick={signIn}
                  className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-amber-600 px-3 text-xs font-medium text-white hover:bg-amber-700"
                >
                  <LogIn className="h-3.5 w-3.5" />
                  重新登录
                </button>
              </div>
            )}
            {activeTab === 'chat' && (
              <ChatPage
                token={token}
                authLoading={auth.isLoading || Boolean(auth.activeNavigator)}
                userScope={userScope}
                onLogin={signIn}
                initialPrompt={pendingPrompt}
                onClearInitialPrompt={() => setPendingPrompt(null)}
                onOpenDocument={(id, chunkId) => navigate('wiki', id, chunkId)}
                onSaveAsKnowledge={(title, content) => {
                  setPendingDraft({ title, content });
                  navigate('knowledge');
                }}
              />
            )}
            {activeTab !== 'chat' && !token && (
              <section aria-label="登录后继续" className="rounded-2xl border border-slate-200 bg-white p-6">
                <h1 className="font-semibold">
                  {activeTab === 'wiki' ? '知识库 · 阅读与手册' : NAV_ITEMS.find(({ key }) => key === activeTab)?.label}
                </h1>
                <p className="mt-2 text-sm text-slate-600">
                  {auth.isLoading ? '正在检查登录态…' : '登录后查看此工作台。'}
                </p>
                {!auth.isLoading && (
                  <button type="button" onClick={signIn}
                    className="mt-3 rounded-lg bg-slate-900 px-3 py-2 text-sm text-white">立即登录</button>
                )}
              </section>
            )}
            {token && (activeTab === 'knowledge' || activeTab === 'wiki') && (
              <div className="mb-4 inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-xs">
                <button
                  type="button"
                  onClick={() => navigate('knowledge')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
                    activeTab === 'knowledge'
                      ? 'bg-slate-900 text-white shadow-xs'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <Database className="h-3.5 w-3.5" />
                  文档与空间
                </button>
                <button
                  type="button"
                  onClick={() => navigate('wiki')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
                    activeTab === 'wiki'
                      ? 'bg-slate-900 text-white shadow-xs'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <BookMarked className="h-3.5 w-3.5" />
                  阅读与手册
                </button>
              </div>
            )}
            {token && activeTab === 'knowledge' && (
              <KnowledgePage
                key={userScope ?? 'guest'}
                token={token}
                userScope={userScope}
                canManageProjects={currentIdentity?.role === 'admin'}
                draft={pendingDraft}
                onClearDraft={() => setPendingDraft(null)}
                onOpenDocument={(id) => navigate('wiki', id)}
              />
            )}
            {token && activeTab === 'wiki' && (
              <WikiPage
                key={userScope ?? 'guest'}
                token={token}
                documentId={location.documentId}
                chunkId={location.chunkId}
                onOpenDocument={(id) => navigate('wiki', id)}
              />
            )}
            {token && activeTab === 'review' && <ReviewPage key={userScope} token={token} />}
            {token && activeTab === 'analytics' && <AnalyticsPage key={userScope} token={token} />}
            {token && activeTab === 'governance' && <GovernancePage key={userScope} token={token} />}
            {token && activeTab === 'models' && <ModelsPage key={userScope} token={token} />}
          </div>
        </main>
      </div>

      {/* 全局 Command-K 快捷面板 */}
      {cmdOpen && (
        <dialog
          ref={commandDialog}
          aria-label="快速查找知识"
          onCancel={(event) => { event.preventDefault(); setCmdOpen(false); }}
          onClick={(event) => { if (event.target === event.currentTarget) setCmdOpen(false); }}
          className="mx-auto mt-20 w-[calc(100%-2rem)] max-w-xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl backdrop:bg-slate-900/40"
        >
          <div>
            <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-3">
              <Search className="h-4 w-4 text-slate-400" />
              <input
                autoFocus
                aria-label="搜索文档或输入问题"
                value={cmdQuery}
                onChange={(e) => setCmdQuery(e.target.value)}
                placeholder="输入关键词搜索已授权文档，或回车直接向 AI 提问…"
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && cmdQuery.trim()) {
                    setPendingPrompt(cmdQuery.trim());
                    navigate('chat');
                    setCmdOpen(false);
                    setCmdQuery('');
                  }
                }}
                className="flex-1 text-sm outline-none placeholder:text-slate-400"
              />
              <button
                type="button"
                onClick={() => setCmdOpen(false)}
                aria-label="关闭快速查找"
                className="rounded-md p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="max-h-80 overflow-y-auto p-2 space-y-2 text-xs">
              {cmdQuery.trim() && (
                <button
                  type="button"
                  onClick={() => {
                    setPendingPrompt(cmdQuery.trim());
                    navigate('chat');
                    setCmdOpen(false);
                    setCmdQuery('');
                  }}
                  className="w-full flex items-center gap-2 rounded-xl bg-indigo-50 px-3 py-2 text-left text-indigo-700 hover:bg-indigo-100"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  向 AI 问答台提问：「{cmdQuery.trim()}」
                </button>
              )}

              <div>
                <div className="px-2 py-1 text-[11px] font-medium text-slate-400">快速切换工作台</div>
                <div className="grid grid-cols-2 gap-1">
                  {NAV_ITEMS.map(({ key, label, icon: Icon }) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => {
                        navigate(key);
                        setCmdOpen(false);
                      }}
                      className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-left text-slate-700 hover:bg-slate-100"
                    >
                      <Icon className="h-3.5 w-3.5 text-slate-500" />
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              {cmdDocs.length > 0 && (
                <div>
                  <div className="px-2 py-1 text-[11px] font-medium text-slate-400">
                    已授权文档（点击直达在线 Wiki）
                  </div>
                  <div className="space-y-0.5">
                    {cmdDocs.map((d) => (
                      <WorkspaceDocumentLink
                        key={d.id}
                        documentId={d.id}
                        onOpen={(id) => {
                          navigate('wiki', id);
                          setCmdOpen(false);
                        }}
                        className="w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left hover:bg-slate-100"
                      >
                        <span className="inline-flex items-center gap-2 truncate text-slate-700">
                          <FileText className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
                          <span className="truncate">{d.title}</span>
                        </span>
                        <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
                          {formatAuthorityTier(d.authority_tier)}
                        </span>
                      </WorkspaceDocumentLink>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </dialog>
      )}
    </div>
  );
}
