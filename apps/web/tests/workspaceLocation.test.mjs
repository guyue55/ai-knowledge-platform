import assert from 'node:assert/strict';
import test from 'node:test';
import { readWorkspaceLocation, workspaceHref, workspaceSigninTarget, workspaceViews } from '../src/layouts/workspaceLocation.ts';

test('七个页面使用可往返的工作台地址', () => {
  for (const view of workspaceViews) {
    assert.deepEqual(readWorkspaceLocation(new URL(workspaceHref({ view }), 'http://localhost').search), { view });
  }
});

test('文档标识仅在 Wiki 有效并按查询参数编码', () => {
  const wiki = { view: 'wiki', documentId: '原文/A&3' };
  assert.deepEqual(readWorkspaceLocation(new URL(workspaceHref(wiki), 'http://localhost').search), wiki);
  assert.deepEqual(readWorkspaceLocation('?view=models&doc=123'), { view: 'models' });
  assert.deepEqual(readWorkspaceLocation('?view=other&doc=123'), { view: 'chat' });
});

test('认证回跳只保留工作台参数', () => {
  assert.equal(workspaceSigninTarget('?view=wiki&doc=doc_1&code=unused&state=unused'), '/?view=wiki&doc=doc_1');
  assert.equal(workspaceSigninTarget('https://example.invalid/'), '/');
  assert.equal(workspaceSigninTarget(undefined), '/');
});

test('引用定位随文档链接和登录回跳保留', () => {
  const href = '/?view=wiki&doc=doc_1&chunk=chunk_1';
  assert.equal(workspaceSigninTarget(href.slice(1)), href);
  assert.deepEqual(readWorkspaceLocation('?view=wiki&chunk=chunk_1'), { view: 'wiki' });
});
