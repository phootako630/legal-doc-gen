// 「补充材料后有变化」（#598）：审核页列哪些、每条怎么写、哪几栏能「改用新值」。
// 哪些算变化由后端判断（services/supplement_changes.py），这里只去掉审核页不显示的字段
import { fieldNameMap, reviewFieldKeys } from './field-map';
import type { CaseState, SupplementChange } from './types';

export interface ShownChange {
  key: string;
  label: string;
  /** 补充前、补充后系统给出的值；没有值的写「（空）」 */
  before: string;
  after: string;
  /** 律师改过、现在仍按律师的：律师填的值，空串是清空了。没改过、已改用新值的为 null */
  lawyer: string | null;
}

const SHOWN = new Set(reviewFieldKeys);
/** 没读到的、按规则不写这一句的都没有值，后端不分，不能一律说成没读到 */
const EMPTY = '（空）';
const valueText = (value: string | null) => value?.trim() || EMPTY;

export function shownChanges(
  caseState: Pick<CaseState, 'supplement_changes'>,
  edits: Record<string, string>,
): ShownChange[] {
  const changes = (caseState.supplement_changes ?? []).filter((c) => SHOWN.has(c.key));
  return changes.map((c) => ({
    key: c.key,
    label: fieldNameMap[c.key] ?? c.key,
    before: valueText(c.old),
    after: valueText(c.new),
    lawyer: c.lawyer_value === null ? null : (edits[c.key] ?? null),
  }));
}

/** 律师改过、补充后系统给出别的值的几栏（字段 key → 新值）：字段表那一栏给「改用新值」 */
export function newValues(changes: SupplementChange[] = []): Record<string, string> {
  const offered = changes.filter((c) => c.lawyer_value !== null);
  return Object.fromEntries(offered.map((c) => [c.key, valueText(c.new)]));
}

/** 断点重新问时，律师之前定的值；第一次问的为 null */
export function previousAnswer(
  previous: Record<string, string> | undefined,
  key: string,
): string | null {
  const value = previous?.[key];
  if (value === undefined) return null;
  return value.trim() ? `您之前定的是：${value}` : '您之前没有填，当时留空';
}
