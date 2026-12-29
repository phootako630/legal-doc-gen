// 审核页「需处理」清单（#586）：代码按字段当前状态和校验结论归组，不调模型。与字段表同一份状态，律师改好一项就少一项。
// 分不清本案合同是一个原因影响很多字段，单独合成一件事放最前；哪些字段受影响由后端给，不看来源文字判断。
import { buildEditedRows, conflictKeysOf, withValidations } from './build-review-fields';
import { needsAttention } from './field-groups';
import type { LiveValidations } from './live-validations';
import { isOcrSource, stripCitedFilenames } from './ocr-source';
import { sourceText } from './source-text';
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

/** 律师把系统取到的值清空了：来源说的是原来那个值，不是为什么空着 */
export const CLEARED_REASON = '已清空，请填写';

function reasonOf(row: ReviewField): string {
  const cleared = row.editedValue !== undefined && !row.editedValue.trim() && !!row.value?.trim();
  return cleared ? CLEARED_REASON : sourceText(row.src.replace(/^按律师规则：/, '').trim());
}

/** 原因相同的合成一条，按字段表的顺序 */
function byReason(rows: ReviewField[]): AttentionItem[] {
  const items = new Map<string, AttentionItem>();
  for (const row of rows) {
    const reason = reasonOf(row);
    const item = items.get(reason) ?? { rows: [], reason };
    item.rows.push(row);
    items.set(reason, item);
  }
  return [...items.values()];
}

/** 只因扫描识别要核对的一条说明 */
export const SCANNED_REASON = '这几项从扫描件识别，请对照上传材料核对';

/**
 * 后端附在出处里的提醒「（另有类型不明的材料《…》，请核对这一项出自的是不是本案合同，待核实）」，取出其中的材料名。
 * 开头与 backend/app/services/derived_fields.py 的 UNKNOWN_MATERIAL_LEAD 相同，整句由 clause_source.mark_unknown_materials
 * 拼成；那边改了写法，这里要跟着改
 */
const UNKNOWN_MATERIAL_RE = /（另有类型不明的材料((?:《[^》]*》、?)+)，请核对[^（）]*）/;
/** 后端给扫描识别的字段统一标的附注；有时与别的说明写在同一个括号里（「（多份取最晚；OCR识别，请核实）」），只认这一句 */
const SCANNED_NOTE_RE = /OCR识别，请核实/g;
/**
 * 模型在质保期出处里注明的起算点就是验收合格（「自电梯验收合格之日起算」「起算点为验收合格之日」）：正常情形，不用提醒。
 * 只去掉这一种写法，「自验收合格并移交之日起算」会剩下「并移交之日起算」，仍算另有说明
 */
const ACCEPTED_START_RE = /(?:起算点[为是：:]?)?自?(?:电梯)?验收合格(?:之日|日)?(?:起算|起)?/g;
/**
 * 出处里写着这些，就是另有疑问、系统动过原文，或取法要让律师知道：原文未找到、AI 归纳、按代码核对改写、合同可能未读完、
 * 审批表同时列两份合同、报告重复不计数、条款号换成更具体的、质保期不自验收合格起算等
 */
const OTHER_DOUBT_RE =
  /核实|核对|按律师规则|未找到|归纳|改写|可能|原抽取|原条款|同时列|不重复计数|更具体|起算|之日起/;

/** 去掉文件名、类型不明材料的提醒、扫描附注和正常的起算点后，出处里还写着别的说明：不能并进只写一个原因的那几条 */
function hasOtherDoubt(src: string): boolean {
  const rest = stripCitedFilenames(src.replace(UNKNOWN_MATERIAL_RE, ''))
    .replace(SCANNED_NOTE_RE, '')
    .replace(ACCEPTED_START_RE, '');
  return OTHER_DOUBT_RE.test(rest);
}

/** 只因另有类型不明的材料要核对（从扫描件识别的也算，合成的那条里一并提醒） */
function onlyUnknownMaterial(row: ReviewField): boolean {
  return UNKNOWN_MATERIAL_RE.test(row.src) && !hasOtherDoubt(row.src);
}

/** 只因从扫描件识别要核对；带类型不明材料提醒的不算，否则那句提醒会被盖住 */
function onlyScanned(row: ReviewField): boolean {
  return (
    stripCitedFilenames(row.src).search(SCANNED_NOTE_RE) >= 0 &&
    !UNKNOWN_MATERIAL_RE.test(row.src) &&
    !hasOtherDoubt(row.src)
  );
}

function unknownMaterialReason(rows: ReviewField[]): string {
  const names = UNKNOWN_MATERIAL_RE.exec(rows[0].src)?.[1] ?? '';
  const scanned = rows.some((r) => isOcrSource(r.src)) ? '；从扫描件识别的，也请对照上传材料核对' : '';
  return `另有类型不明的材料${names}，请核对这几项出自的是不是本案合同${scanned}`;
}

/** 从合同读出的十几项出处各写各的页码，原因其实一样：各合成一条放最后，免得淹没各有疑问的几项 */
function verifyItems(rows: ReviewField[]): AttentionItem[] {
  const merged: AttentionItem[] = [];
  const merge = (same: ReviewField[], reason: (same: ReviewField[]) => string) => {
    if (same.length > 1) merged.push({ rows: same, reason: reason(same) });
  };
  merge(rows.filter(onlyUnknownMaterial), unknownMaterialReason);
  merge(rows.filter(onlyScanned), () => SCANNED_REASON);
  const covered = new Set(merged.flatMap((item) => item.rows));
  return [...byReason(rows.filter((r) => !covered.has(r))), ...merged];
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
  const rows = buildEditedRows(current.extracted_fields, current.validations, edits);
  const waiting = live.refreshed?.contract_unclear_fields;
  const unclear = current.contract_unclear;
  return groupAttention(
    withValidations(rows, fields, live.validations),
    live.validations,
    unclear && waiting ? { ...unclear, fields: waiting } : unclear,
  );
}
