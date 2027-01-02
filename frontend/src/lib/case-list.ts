// 「我的案件」的显示口径：状态文字、案件名称、几天后清除、还没生成起诉状的案件数。时间一律按北京时间
import { formatDateTime } from './short-time';
import type { CaseSummary } from './types';

export const CASE_STATUS_LABEL: Record<CaseSummary['status'], string> = {
  analyzing: '分析中',
  pending: '等您选择',
  review: '待核对',
  generated: '已生成起诉状',
  failed: '分析失败',
  unreadable: '暂时读不出',
};

const UNFINISHED: CaseSummary['status'][] = ['analyzing', 'pending', 'review'];

/**
 * 还没生成过起诉状、可以接着做的案件数。分析失败的不算：可以重新分析，也可能已经重新上传成了另一个案件，
 * 算进来会一直提醒到清除；暂时读不出的不知道生成过没有，也不算；补充材料、改选本案合同之前生成过的也不算，列表里另有提示。
 */
export function unfinishedCount(cases: CaseSummary[]): number {
  return cases.filter((c) => UNFINISHED.includes(c.status) && !c.generated_before_supplement).length;
}

/** 状态下面的提示，一条一行 */
export function statusHints(c: CaseSummary): string[] {
  if (c.status === 'failed') return c.can_reanalyze ? [] : ['请重新上传材料'];
  if (c.status === 'unreadable') return ['请稍后刷新'];
  const hints = [];
  if (c.generated_before_supplement) hints.push('重新分析过，请重新生成起诉状');
  else if (c.changed_since_generated) hints.push('之后又改过，请重新生成');
  if (c.supplement_failed) {
    hints.push(c.failed_contract_choice ? '改选本案合同没有分析成功' : '补充的材料没有分析成功');
  }
  return hints;
}

/** 认不出被告时用第一份材料的文件名帮律师认案件 */
export function caseName(c: CaseSummary): { name: string; hint: string | null } {
  if (c.status === 'unreadable') return { name: '名称暂时读不出', hint: null };
  if (c.defendant_name) return { name: c.defendant_name, hint: null };
  return { name: '未识别被告', hint: c.first_file ?? null };
}

const DAY_MS = 86_400_000;
const BEIJING_OFFSET_MS = 8 * 3_600_000; // 北京时间没有夏令时，固定加 8 小时

const beijingDay = (ms: number) => Math.floor((ms + BEIJING_OFFSET_MS) / DAY_MS);

export interface PurgeInfo {
  /** 「3 天后清除」「今天 15:20 清除」 */
  text: string;
  /** 不足 24 小时：标红并在案件顶部提醒 */
  lastDay: boolean;
  expired: boolean;
}

export function purgeInfo(expiresAt: number, nowMs: number): PurgeInfo {
  const at = expiresAt * 1000;
  const left = at - nowMs;
  if (left <= 0) return { text: '已到期清除', lastDay: true, expired: true };
  if (left >= DAY_MS) {
    return { text: `${Math.floor(left / DAY_MS)} 天后清除`, lastDay: false, expired: false };
  }
  const day = beijingDay(at) === beijingDay(nowMs) ? '今天' : '明天';
  return { text: `${day} ${formatDateTime(expiresAt).slice(11)} 清除`, lastDay: true, expired: false };
}
