// 审核页「需处理」清单（#586）：代码按字段当前状态和校验结论归组，不调模型。与字段表同一份状态，律师改好一项就少一项。
// 分不清本案合同是一个原因影响很多字段，单独合成一件事放最前；哪些字段受影响由后端给，不看来源文字判断。
import { buildReviewFields, conflictKeysOf, withValidations } from './build-review-fields';
import { needsAttention } from './field-groups';
import type { LiveValidations } from './live-validations';
import { stripCitedFilenames } from './ocr-source';
import type { CaseState, ExtractedFields, FieldStatus, ReviewField, ValidationCheck } from './types';

/** 一条：同一个原因的几个字段 */
export interface AttentionItem {
  rows: ReviewField[];
  /** 为什么要处理；说不出时为空 */
  reason: string;
}

export interface AttentionList {
  /** 需处理的字段数，与字段表「只看需处理的（N）」相同 */
  total: number;
  /** 分不清本案合同：先定下来，其余的才好填 */
  unclear: { contracts: string[]; reason: string; rows: ReviewField[] } | null;
  conflicts: AttentionItem[];
  missing: AttentionItem[];
  verify: AttentionItem[];
  /** 核对通过、但要律师知道的（如缺材料、台数按律师确认的取） */
  reminders: string[];
  passed: string[];
  /** 没读全、没法核对的 */
  skipped: string[];
}

/** 来源说明相同的合成一条，按字段表的顺序 */
function byReason(rows: ReviewField[]): AttentionItem[] {
  const items = new Map<string, AttentionItem>();
  for (const row of rows) {
    const reason = row.src.replace(/^按律师规则：/, '').trim();
    const item = items.get(reason) ?? { rows: [], reason };
    item.rows.push(row);
    items.set(reason, item);
  }
  return [...items.values()];
}

/** 只因扫描识别要核对的一条说明 */
export const SCANNED_REASON = '这几项从扫描件识别，请对照原件核对';

/** 直接从扫描件读出、没有别的疑问：后端统一标了附注，又不是推出来的，也没写其他待核实的原因 */
function onlyScanned(row: ReviewField): boolean {
  const src = stripCitedFilenames(row.src);
  return src.includes('OCR识别，请核实') && !/待核实|按律师规则/.test(src);
}

/** 扫描合同读出的十几项出处各写各的页码，原因其实一样：合成一条放最后，免得淹没各有疑问的几项 */
function verifyItems(rows: ReviewField[]): AttentionItem[] {
  const scanned = rows.filter(onlyScanned);
  if (scanned.length < 2) return byReason(rows);
  const others = byReason(rows.filter((r) => !scanned.includes(r)));
  return [...others, { rows: scanned, reason: SCANNED_REASON }];
}

/** 每项校验冲突一条，写明哪里对不上；没有校验说明的（来源里写着「不一致」）接在后面 */
function conflictItems(rows: ReviewField[], checks: ValidationCheck[]): AttentionItem[] {
  const explained = checks
    .filter((c) => c.is_conflict)
    .map((c) => {
      const keys = conflictKeysOf(c);
      return { rows: rows.filter((r) => keys.includes(r.key)), reason: c.message };
    });
  const covered = new Set(explained.flatMap((item) => item.rows));
  return [...explained, ...byReason(rows.filter((r) => !covered.has(r)))];
}

/** rows：字段表当前显示的各行（withValidations 刷新过的） */
export function groupAttention(
  rows: ReviewField[],
  checks: ValidationCheck[],
  unclear: CaseState['contract_unclear'],
): AttentionList {
  const todo = rows.filter(needsAttention);
  const waiting = unclear
    ? todo.filter((r) => r.status !== 'conflict' && unclear.fields.includes(r.key))
    : [];
  const of = (status: FieldStatus) =>
    todo.filter((r) => r.status === status && !waiting.includes(r));
  const messages = (keep: (c: ValidationCheck) => boolean) => checks.filter(keep).map((c) => c.message);
  return {
    total: todo.length,
    unclear:
      unclear && waiting.length > 0
        ? { contracts: unclear.contracts, reason: unclear.reason, rows: waiting }
        : null,
    conflicts: conflictItems(of('conflict'), checks),
    missing: byReason(of('missing')),
    verify: verifyItems(of('ocr_uncertain')),
    reminders: messages((c) => c.applicable && c.passed && !!c.needs_review),
    passed: messages((c) => c.applicable && c.passed && !c.needs_review),
    skipped: messages((c) => !c.applicable && !c.passed),
  };
}

/** 审核页此刻的清单；fields 是字段表当前显示的字段（重新推出的已换进来，见 refreshedCase） */
export function attentionList(
  current: CaseState,
  fields: ExtractedFields,
  edits: Record<string, string>,
  live: LiveValidations,
): AttentionList {
  const rows = buildReviewFields(current.extracted_fields, current.validations).map((r) =>
    r.key in edits ? { ...r, editedValue: edits[r.key] } : r,
  );
  const waiting = live.refreshed?.contract_unclear_fields;
  const unclear = current.contract_unclear;
  return groupAttention(
    withValidations(rows, fields, live.validations),
    live.validations,
    unclear && waiting ? { ...unclear, fields: waiting } : unclear,
  );
}
