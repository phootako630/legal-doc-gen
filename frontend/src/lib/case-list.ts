// 「我的案件」的显示口径：状态文字、案件名称、几天后清除、还没生成起诉状的案件数。时间一律按北京时间
import type { CaseSummary } from './types';

export const CASE_STATUS_LABEL: Record<CaseSummary['status'], string> = {
  analyzing: '分析中',
  pending: '等您选择',
  review: '待审核',
  generated: '已生成起诉状',
  failed: '分析失败',
  unreadable: '暂时读不出',
};

const UNFINISHED: CaseSummary['status'][] = ['analyzing', 'pending', 'review'];

/**
 * 还没生成过起诉状、可以接着做的案件数。分析失败的不算：可以重新分析，也可能已经重新上传成了另一个案件，
 * 算进来会一直提醒到清除；暂时读不出的不知道生成过没有，也不算。
 */
export function unfinishedCount(cases: CaseSummary[]): number {
  return cases.filter((c) => UNFINISHED.includes(c.status)).length;
}

/** 认不出被告时用第一份材料的文件名帮律师认案件 */
export function caseName(c: CaseSummary): { name: string; hint: string | null } {
  if (c.status === 'unreadable') return { name: '名称暂时读不出', hint: null };
  if (c.defendant_name) return { name: c.defendant_name, hint: null };
  return { name: '未识别被告', hint: c.first_file ?? null };
}

const DAY_MS = 86_400_000;
const BEIJING_OFFSET_MS = 8 * 3_600_000; // 北京时间没有夏令时，固定加 8 小时

const beijing = (ms: number) => new Date(ms + BEIJING_OFFSET_MS).toISOString();
const beijingDay = (ms: number) => Math.floor((ms + BEIJING_OFFSET_MS) / DAY_MS);

/** 秒级时间戳 → 「12月22日 15:20」 */
export function formatCaseTime(seconds: number): string {
  const iso = beijing(seconds * 1000);
  return `${Number(iso.slice(5, 7))}月${Number(iso.slice(8, 10))}日 ${iso.slice(11, 16)}`;
}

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
  return { text: `${day} ${beijing(at).slice(11, 16)} 清除`, lastDay: true, expired: false };
}
