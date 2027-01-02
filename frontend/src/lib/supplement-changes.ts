// 「重新分析后有变化」（#598）：审核页列哪些、每条怎么写、哪几栏能「改用新值」。
// 哪些算变化由后端判断（services/supplement_changes.py），这里只去掉审核页不显示的字段
import { hasFieldRow } from './build-review-fields';
import { fieldNameMap, reviewFieldKeys } from './field-map';
import type { CaseState, SupplementChange } from './types';

export interface ShownChange {
  key: string;
  label: string;
  /** 重新分析前、后系统给出的值；没有值的写「（空）」 */
  before: string;
  after: string;
  /** 律师改过、现在仍按律师的：律师填的值，空串是清空了。没改过、已改用新值的为 null */
  lawyer: string | null;
  /** 字段表里有这一行，点名称能跳过去；重新分析后没有这一栏、律师也没改过的没有 */
  hasRow: boolean;
}

const SHOWN = new Set(reviewFieldKeys);
/** 没读到的、按规则不写这一句的都没有值，后端不分，不能一律说成没读到 */
const EMPTY = '（空）';
export const valueText = (value: string | null) => value?.trim() || EMPTY;

export function shownChanges(
  caseState: Pick<CaseState, 'supplement_changes' | 'extracted_fields'>,
  edits: Record<string, string>,
): ShownChange[] {
  const changes = (caseState.supplement_changes ?? []).filter((c) => SHOWN.has(c.key));
  return changes.map((c) => ({
    key: c.key,
    label: fieldNameMap[c.key] ?? c.key,
    before: valueText(c.old),
    after: valueText(c.new),
    lawyer: c.lawyer_value === null ? null : (edits[c.key] ?? null),
    hasRow: hasFieldRow(caseState.extracted_fields, edits, c.key),
  }));
}

/** 律师改过、重新分析后系统给出别的值的几栏：字段表那一栏给「改用新值」 */
export function newValueKeys(changes: SupplementChange[] = []): ReadonlySet<string> {
  return new Set(changes.filter((c) => c.lawyer_value !== null).map((c) => c.key));
}

/** 改选本案合同之前律师改过、到现在还没再动过的几栏（#640）：可能是按原来的合同改的，要核对 */
export function editsToCheck(
  { edits_before_choice: before = {} }: Pick<CaseState, 'edits_before_choice'>,
  edits: Record<string, string>,
): { key: string; label: string }[] {
  return reviewFieldKeys
    .filter((key) => key in before && edits[key] === before[key])
    .map((key) => ({ key, label: fieldNameMap[key] ?? key }));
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
