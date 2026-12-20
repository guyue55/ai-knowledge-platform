import assert from 'node:assert/strict';
import test from 'node:test';
import {
  AUTO_SIGNIN_COOLDOWN_MS,
  AUTO_SIGNIN_LOCK_KEY,
  clearExplicitLogout,
  EXPLICIT_LOGOUT_KEY,
  markAutoSigninAttempt,
  markExplicitLogout,
  shouldAutoRedirectToLogin,
} from '../src/auth/autoSigninGuard.ts';

function makeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, v),
    removeItem: (k) => map.delete(k),
  };
}

const baseInput = {
  isProtectedRoute: true,
  hasAuthCallbackParams: false,
  isAuthenticated: false,
  isLoading: false,
  hasActiveNavigator: false,
  hasError: false,
  hasAttemptedInMount: false,
  nowMs: 1_000_000,
};

test('受保护页首次未登录且无异常时允许自动跳转登录', () => {
  assert.equal(shouldAutoRedirectToLogin(baseInput, makeStorage()), true);
});

test('任一防死循环守卫触发时必须阻止自动跳转', () => {
  const storage = makeStorage();
  assert.equal(shouldAutoRedirectToLogin({ ...baseInput, isProtectedRoute: false }, storage), false);
  assert.equal(shouldAutoRedirectToLogin({ ...baseInput, hasAuthCallbackParams: true }, storage), false);
  assert.equal(shouldAutoRedirectToLogin({ ...baseInput, isAuthenticated: true }, storage), false);
  assert.equal(shouldAutoRedirectToLogin({ ...baseInput, isLoading: true }, storage), false);
  assert.equal(shouldAutoRedirectToLogin({ ...baseInput, hasActiveNavigator: true }, storage), false);
  assert.equal(shouldAutoRedirectToLogin({ ...baseInput, hasError: true }, storage), false);
  assert.equal(shouldAutoRedirectToLogin({ ...baseInput, hasAttemptedInMount: true }, storage), false);
});

test('主动退出标记生效时不发生幽灵回跳，清除后恢复', () => {
  const storage = makeStorage();
  markExplicitLogout(storage);
  assert.equal(storage.getItem(EXPLICIT_LOGOUT_KEY), '1');
  assert.equal(shouldAutoRedirectToLogin(baseInput, storage), false);

  clearExplicitLogout(storage);
  assert.equal(shouldAutoRedirectToLogin(baseInput, storage), true);
});

test('短冷却时间内不重复自动跳转，超过冷却期后允许重试', () => {
  const storage = makeStorage();
  markAutoSigninAttempt(storage, 1_000_000);
  assert.equal(storage.getItem(AUTO_SIGNIN_LOCK_KEY), '1000000');
  assert.equal(
    shouldAutoRedirectToLogin({ ...baseInput, nowMs: 1_000_000 + AUTO_SIGNIN_COOLDOWN_MS - 1 }, storage),
    false,
  );
  assert.equal(
    shouldAutoRedirectToLogin({ ...baseInput, nowMs: 1_000_000 + AUTO_SIGNIN_COOLDOWN_MS }, storage),
    true,
  );
});

test('storage 异常或损坏记录不会导致崩溃或误拦截', () => {
  const broken = { getItem: () => { throw new Error('blocked'); } };
  assert.equal(shouldAutoRedirectToLogin(baseInput, broken), true);
  assert.equal(shouldAutoRedirectToLogin(baseInput, makeStorage({ [AUTO_SIGNIN_LOCK_KEY]: 'NaN' })), true);
});
