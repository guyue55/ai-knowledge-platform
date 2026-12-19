export const workspaceViews = ['chat', 'knowledge', 'wiki', 'review', 'analytics', 'governance', 'models'] as const;
export type WorkspaceView = (typeof workspaceViews)[number];

export interface WorkspaceLocation {
  view: WorkspaceView;
  documentId?: string;
  chunkId?: string;
}

function isWorkspaceView(value: unknown): value is WorkspaceView {
  return workspaceViews.some((view) => view === value);
}

export function readWorkspaceLocation(search: string): WorkspaceLocation {
  const params = new URLSearchParams(search);
  const view = params.get('view');
  if (!isWorkspaceView(view)) return { view: 'chat' };
  const documentId = view === 'wiki' ? params.get('doc')?.trim() : undefined;
  if (!documentId) return { view };
  const chunkId = params.get('chunk')?.trim();
  return chunkId ? { view, documentId, chunkId } : { view, documentId };
}

export function workspaceHref({ view, documentId, chunkId }: WorkspaceLocation): string {
  const params = new URLSearchParams();
  if (view !== 'chat') params.set('view', view);
  if (view === 'wiki' && documentId) {
    params.set('doc', documentId);
    if (chunkId) params.set('chunk', chunkId);
  }
  const search = params.toString();
  return search ? `/?${search}` : '/';
}

export function workspaceSigninTarget(state: unknown): string {
  // 只恢复工作台参数，避免把认证回调参数或外部地址写回浏览器地址栏。
  return workspaceHref(readWorkspaceLocation(typeof state === 'string' ? state : ''));
}
