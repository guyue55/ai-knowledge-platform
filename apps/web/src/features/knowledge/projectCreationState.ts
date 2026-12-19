export interface PendingProjectCreation {
  requestId: string;
  name: string;
}

export function projectCreationKey(scope: string) {
  return `ai_kb_project_creation_v1:${scope}`;
}

export function readProjectCreation(storage: Storage, scope: string): PendingProjectCreation | undefined {
  try {
    const raw = storage.getItem(projectCreationKey(scope));
    if (!raw) return undefined;
    const draft: unknown = JSON.parse(raw);
    if (!draft || typeof draft !== 'object' || !('requestId' in draft) || !('name' in draft)) return undefined;
    if (typeof draft.requestId !== 'string' || typeof draft.name !== 'string' || !draft.name.trim()) return undefined;
    return { requestId: draft.requestId, name: draft.name };
  } catch {
    return undefined;
  }
}
