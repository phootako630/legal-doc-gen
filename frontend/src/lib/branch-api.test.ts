// 原告信息表更新日期写法的测试：不是今年的带年份，没有或认不出的写「未知」
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { formatBranchDate } from './branch-api';

beforeEach(() => void vi.useFakeTimers({ now: Date.UTC(2026, 11, 24) }));
afterEach(() => void vi.useRealTimers());

it('更新日期的写法', () => {
  expect(formatBranchDate('2026-09-29T10:00:00+08:00')).toBe('9月29日');
  expect(formatBranchDate('2025-09-29T10:00:00+08:00')).toBe('2025年9月29日');
  expect(formatBranchDate(null)).toBe('未知');
  expect(formatBranchDate('以前')).toBe('未知');
});
