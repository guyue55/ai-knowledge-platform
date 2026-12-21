import assert from 'node:assert/strict';
import test from 'node:test';
import { buildPageItems } from '../src/components/ui/paginationItems.ts';

test('总页数不超过 7 页时展示全部页码', () => {
  assert.deepEqual(buildPageItems(1, 1), [1]);
  assert.deepEqual(buildPageItems(3, 5), [1, 2, 3, 4, 5]);
  assert.deepEqual(buildPageItems(7, 7), [1, 2, 3, 4, 5, 6, 7]);
});

test('总页数超过 7 页时按当前页折叠并保留首尾页', () => {
  assert.deepEqual(buildPageItems(1, 10), [1, 2, 'ellipsis', 10]);
  assert.deepEqual(buildPageItems(5, 10), [1, 'ellipsis', 4, 5, 6, 'ellipsis', 10]);
  assert.deepEqual(buildPageItems(10, 10), [1, 'ellipsis', 9, 10]);
});
