/** 自动跳转登录的纯守卫逻辑，防止 OIDC 回调死循环与主动退出后“幽灵回跳”。 */

export const EXPLICIT_LOGOUT_KEY = 'ai_kb_explicit_logout';
export const AUTO_SIGNIN_LOCK_KEY = 'ai_kb_auto_signin_lock_at';
export const AUTO_SIGNIN_COOLDOWN_MS = 15_000;

type StorageReader = Pick<Storage, 'getItem'>;
type StorageWriter = Pick<Storage, 'setItem' | 'removeItem'>;

export interface AutoSigninInput {
  isProtectedRoute: boolean;
  hasAuthCallbackParams: boolean;
  isAuthenticated: boolean;
  isLoading: boolean;
  hasActiveNavigator: boolean;
  hasError: boolean;
  hasAttemptedInMount: boolean;
  nowMs?: number;
}

export function isExplicitLogout(storage: StorageReader | undefined): boolean {
  try {
    return storage?.getItem(EXPLICIT_LOGOUT_KEY) === '1';
  } catch {
    return false;
  }
}

export function markExplicitLogout(storage: StorageWriter | undefined): void {
  try {
    storage?.setItem(EXPLICIT_LOGOUT_KEY, '1');
  } catch {
    // 忽略浏览器隐私模式或存储受限
  }
}

export function clearExplicitLogout(storage: StorageWriter | undefined): void {
  try {
    storage?.removeItem(EXPLICIT_LOGOUT_KEY);
  } catch {
    // 忽略存储受限
  }
}

export function isAutoSigninCoolingDown(
  storage: StorageReader | undefined,
  nowMs: number = Date.now(),
): boolean {
  try {
    const raw = storage?.getItem(AUTO_SIGNIN_LOCK_KEY);
    if (!raw) return false;
    const lockedAt = Number(raw);
    if (!Number.isFinite(lockedAt) || lockedAt > nowMs) return false;
    return nowMs - lockedAt < AUTO_SIGNIN_COOLDOWN_MS;
  } catch {
    return false;
  }
}

export function markAutoSigninAttempt(
  storage: StorageWriter | undefined,
  nowMs: number = Date.now(),
): void {
  try {
    storage?.setItem(AUTO_SIGNIN_LOCK_KEY, String(nowMs));
  } catch {
    // 忽略存储受限
  }
}

/** 仅在全部守卫通过时允许对受保护页面自动触发 signinRedirect。 */
export function shouldAutoRedirectToLogin(
  input: AutoSigninInput,
  storage: StorageReader | undefined,
): boolean {
  if (!input.isProtectedRoute) return false;
  if (input.hasAuthCallbackParams) return false;
  if (input.isAuthenticated) return false;
  if (input.isLoading) return false;
  if (input.hasActiveNavigator) return false;
  if (input.hasError) return false;
  if (input.hasAttemptedInMount) return false;
  if (isExplicitLogout(storage)) return false;
  if (isAutoSigninCoolingDown(storage, input.nowMs)) return false;
  return true;
}
