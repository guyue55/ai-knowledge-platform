import assert from 'node:assert/strict';
import test from 'node:test';
import { projectCreationKey, readProjectCreation } from '../src/features/knowledge/projectCreationState.ts';

test('刷新可恢复同一原始申请且不串空间或账户', () => {
  const saved = { requestId: '7aebf31e-3f22-4ca7-a62b-f6099c47ac17', name: '原始知识库名' };
  const storage = new Map([[projectCreationKey('space:a'), JSON.stringify(saved)]]);
  const session = { getItem: (key) => storage.get(key) ?? null };
  assert.deepEqual(readProjectCreation(session, 'space:a'), saved);
  assert.equal(readProjectCreation(session, 'space:b'), undefined);
  assert.equal(readProjectCreation(session, 'other:a'), undefined);
  storage.delete(projectCreationKey('space:a'));
  assert.equal(readProjectCreation(session, 'space:a'), undefined);
});

test('损坏或不可读取的记录不会冒充待确认申请', () => {
  assert.equal(readProjectCreation({ getItem: () => '{broken' }, 'space:a'), undefined);
  assert.equal(readProjectCreation({ getItem: () => '{"name":"test"}' }, 'space:a'), undefined);
  assert.equal(readProjectCreation({ getItem: () => { throw Error('blocked'); } }, 'space:a'), undefined);
});
