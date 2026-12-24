// 表格里日期、时间写法的测试：北京时间、跨年带年份、日历组件与日期文字互换
import { describe, expect, it } from 'vitest';
import {
  formatDateTime,
  fromLocalDate,
  shortDay,
  shortTime,
  toLocalDate,
  weekday,
} from './short-time';

describe('日期与时间的写法', () => {
  const at = Date.UTC(2026, 11, 22, 16, 5) / 1000;

  it('按北京时间', () => {
    expect(formatDateTime(at)).toBe('2026-12-23 00:05');
    expect(shortTime(at, '2026-12-24')).toBe('12月23日 00:05');
  });

  it('不是今年的带上年份', () => {
    expect(shortTime(at, '2027-01-02')).toBe('2026年12月23日 00:05');
    expect(shortDay('2026-01-05', '2026-12-24')).toBe('1月5日');
    expect(shortDay('2025-01-05', '2026-12-24')).toBe('2025年1月5日');
  });

  it('星期几', () => {
    expect(['2026-12-20', '2026-12-24', '2026-12-26'].map(weekday)).toEqual(['周日', '周四', '周六']);
  });

  it('日历组件的日期与文字互换，不差一天', () => {
    expect(toLocalDate('2026-03-01').getDate()).toBe(1);
    expect(fromLocalDate(toLocalDate('2026-03-01'))).toBe('2026-03-01');
  });
});
