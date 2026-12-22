// 「我的案件」的显示口径：未完成案件数、案件名称、清除时间按北京时间且最后一天标红（数据均为虚构）
import { expect, it } from 'vitest';
import { caseName, formatCaseTime, purgeInfo, unfinishedCount } from './case-list';
import type { CaseStatus, CaseSummary } from './types';

const summary = (over: Partial<CaseSummary> = {}): CaseSummary => ({
  run_id: 'r',
  status: 'review',
  defendant_name: '虚构甲乙置业有限公司',
  project_site: null,
  first_file: '虚构审批表.pdf',
  created_at: 0,
  expires_at: 0,
  changed_since_generated: false,
  ...over,
});

it('未完成：生成过起诉状的不算，生成后又改过的也不算', () => {
  const all: CaseStatus[] = ['analyzing', 'pending', 'review', 'failed', 'generated'];
  const cases = all.map((status) => summary({ status }));
  cases.push(summary({ status: 'generated', changed_since_generated: true }));
  expect(unfinishedCount(cases)).toBe(4);
});

it('没有被告名称时显示「未识别被告」和第一份材料', () => {
  expect(caseName(summary())).toEqual({ name: '虚构甲乙置业有限公司', hint: null });
  expect(caseName(summary({ defendant_name: null }))).toEqual({
    name: '未识别被告',
    hint: '虚构审批表.pdf',
  });
});

const at = (iso: string) => Date.parse(`${iso}+08:00`);
const purge = (expires: string, now: string) => purgeInfo(at(expires) / 1000, at(now));

it('清除时间：距清除不足 24 小时算最后一天，写明今天还是明天几点', () => {
  expect(purge('2026-12-29T15:20:00', '2026-12-22T15:20:01')).toMatchObject({
    text: '6 天后清除',
    lastDay: false,
  });
  expect(purge('2026-12-23T15:20:00', '2026-12-22T15:20:00')).toMatchObject({
    text: '1 天后清除',
    lastDay: false,
  });
  expect(purge('2026-12-23T09:10:00', '2026-12-22T15:20:00')).toMatchObject({
    text: '明天 09:10 清除',
    lastDay: true,
  });
  expect(purge('2026-12-22T15:20:00', '2026-12-22T00:05:00').text).toBe('今天 15:20 清除');
  // 跨北京时间零点（UTC 还是同一天）
  expect(purge('2026-12-23T00:30:00', '2026-12-22T23:50:00').text).toBe('明天 00:30 清除');
  expect(purge('2026-12-22T15:20:00', '2026-12-22T15:20:00').expired).toBe(true);
});

it('发起时间按北京时间显示', () => {
  expect(formatCaseTime(Date.parse('2026-12-31T16:05:00Z') / 1000)).toBe('1月1日 00:05');
});
