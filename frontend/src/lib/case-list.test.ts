// 「我的案件」的显示口径：未完成案件数、案件名称、清除时间按北京时间且最后一天标红（数据均为虚构）
import { expect, it } from 'vitest';
import { caseName, formatCaseTime, purgeInfo, unfinishedCount } from './case-list';
import type { CaseSummary } from './types';

const summary = (over: Partial<CaseSummary> = {}): CaseSummary => ({
  run_id: 'r',
  status: 'review',
  defendant_name: '虚构甲乙置业有限公司',
  project_site: null,
  first_file: '虚构审批表.pdf',
  created_at: 0,
  expires_at: 0,
  changed_since_generated: false,
  can_reanalyze: false,
  ...over,
});

it.each<[CaseSummary['status'], number]>([
  ['analyzing', 1],
  ['pending', 1],
  ['review', 1],
  ['generated', 0],
  ['failed', 0], // 可能已经重新上传成了另一个案件
  ['unreadable', 0], // 不知道生成过没有
])('还没生成起诉状的案件数：%s 算 %i 个', (status, count) => {
  expect(unfinishedCount([summary({ status, changed_since_generated: true })])).toBe(count);
});

it('没有被告名称时显示「未识别被告」和第一份材料', () => {
  expect(caseName(summary())).toEqual({ name: '虚构甲乙置业有限公司', hint: null });
  expect(caseName(summary({ defendant_name: null }))).toEqual({
    name: '未识别被告',
    hint: '虚构审批表.pdf',
  });
});

it('暂时读不出的案件不说成「未识别被告」', () => {
  const unreadable = summary({ status: 'unreadable', defendant_name: null, first_file: null });
  expect(caseName(unreadable)).toEqual({ name: '名称暂时读不出', hint: null });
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
