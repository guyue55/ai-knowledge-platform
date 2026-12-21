import assert from 'node:assert/strict';
import test from 'node:test';
import { fetchWithAuth, registerTokenRefresher } from '../src/api/client.ts';

test('并发 401 仅触发一次静默续期并使用新 token 重试', async () => {
  const origFetch = globalThis.fetch;
  let refreshCalls = 0;
  const authHeaders = [];

  registerTokenRefresher(async () => {
    refreshCalls += 1;
    await new Promise((r) => setTimeout(r, 15));
    return 'tok_fresh';
  });

  globalThis.fetch = async (_url, init) => {
    const auth = new Headers(init?.headers).get('Authorization');
    authHeaders.push(auth);
    if (auth === 'Bearer tok_old') return new Response('expired', { status: 401 });
    return new Response('ok', { status: 200 });
  };

  try {
    const [r1, r2] = await Promise.all([
      fetchWithAuth('/api/v1/feedback', 'tok_old', { method: 'POST' }),
      fetchWithAuth('/api/v1/workspace/projects/p1/export-skill', 'tok_old'),
    ]);
    assert.equal(r1.status, 200);
    assert.equal(r2.status, 200);
    assert.equal(refreshCalls, 1);
    assert.deepEqual(authHeaders, [
      'Bearer tok_old',
      'Bearer tok_old',
      'Bearer tok_fresh',
      'Bearer tok_fresh',
    ]);
  } finally {
    globalThis.fetch = origFetch;
    registerTokenRefresher(null);
  }
});

test('FormData 请求不强塞 Content-Type', async () => {
  const origFetch = globalThis.fetch;
  let contentType = 'unset';
  let auth = null;

  globalThis.fetch = async (_url, init) => {
    const headers = new Headers(init?.headers);
    contentType = headers.get('Content-Type');
    auth = headers.get('Authorization');
    return new Response('{}', { status: 200 });
  };

  try {
    const form = new FormData();
    form.append('project_id', 'p1');
    const res = await fetchWithAuth('/api/v1/workspace/ingest-file', 'tok_1', {
      method: 'POST',
      body: form,
    });
    assert.equal(res.status, 200);
    assert.equal(contentType, null);
    assert.equal(auth, 'Bearer tok_1');
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('续期失败后仍 401 时派发 ai-kb:unauthorized 事件', async () => {
  const origFetch = globalThis.fetch;
  const origWindow = globalThis.window;
  const events = [];

  globalThis.window = { dispatchEvent: (e) => events.push(e.type) };
  registerTokenRefresher(async () => null);
  globalThis.fetch = async () => new Response('unauthorized', { status: 401 });

  try {
    const res = await fetchWithAuth('/api/v1/feedback', 'tok_old', { method: 'POST' });
    assert.equal(res.status, 401);
    assert.deepEqual(events, ['ai-kb:unauthorized']);
  } finally {
    globalThis.fetch = origFetch;
    globalThis.window = origWindow;
    registerTokenRefresher(null);
  }
});
