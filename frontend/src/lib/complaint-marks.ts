// 起诉状全文里的提醒标记计数，以及【待补充】是哪一栏、为什么留空（#422）；都给预览页右侧面板用。
// 计数口径与 complaint-paragraph.ts 的着色一致：
// 缺失 =【待补充】或旧版【高亮缺失：…】，冲突 =【高亮冲突：…】，待核实 = ⚠️ 待核实：…
import { LAWYER_EDIT_SRC } from './build-review-fields';
import { fieldNameMap } from './field-map';
import { sourceText } from './source-text';
import type { MissingField } from './types';

export interface ComplaintMarks {
  missing: number;
  conflict: number;
  uncertain: number;
}

const count = (text: string, re: RegExp) => (text.match(re) ?? []).length;

export function countComplaintMarks(text: string): ComplaintMarks {
  return {
    // 渲染器输出【待补充】，【高亮缺失：…】为旧版标记（兼容保留）
    missing: count(text, /【待补充】|【高亮缺失：[^】]*】/g),
    conflict: count(text, /【高亮冲突：[^】]*】/g),
    uncertain: count(text, /⚠️\s*待核实[：:]/g),
  };
}

/** 后端没有写原因时的说法：不替系统编原因 */
export const NO_MISSING_REASON = '系统没有写明原因，请核对材料后填写';

/** 律师改过、仍有【待补充】的：出处只写着是律师改的，不是留空的原因 */
export const EDITED_BUT_MISSING = '审核页改过这一栏，仍有内容没有填';

/** 提醒面板「缺失」下的一条：栏目名与留空的原因 */
export interface MissingNote {
  key: string;
  label: string;
  reason: string;
}

/**
 * 【待补充】逐条是哪一栏、为什么留空：栏目名与审核页相同，原因照后端写的出处。
 * edits 是律师在审核页改过的字段：联系人清空后是空列表，没有地方写出处，要靠它知道是律师改的
 */
export function missingNotes(
  fields: MissingField[] = [],
  edits: Record<string, string> = {},
): MissingNote[] {
  return fields.map(({ key, src }) => {
    const edited = src === LAWYER_EDIT_SRC || (!src && key in edits);
    return {
      key,
      label: fieldNameMap[key] ?? '其他内容',
      reason: edited ? EDITED_BUT_MISSING : sourceText(src) || NO_MISSING_REASON,
    };
  });
}

/** 原因相同的几栏 */
export interface MissingGroup {
  labels: string[];
  reason: string;
}

/** 原因一字不差的几栏并成一条（如原告信息表里没查到这家分公司，几栏都是这句），按第一栏的先后排；差一个字也不并 */
export function groupMissingNotes(notes: MissingNote[]): MissingGroup[] {
  const groups = new Map<string, string[]>();
  for (const { label, reason } of notes) {
    groups.set(reason, [...(groups.get(reason) ?? []), label]);
  }
  return [...groups].map(([reason, labels]) => ({ labels, reason }));
}
