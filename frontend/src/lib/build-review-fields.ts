// ExtractedFields → ReviewField[] 转换（各行状态）、律师改字段后按重新推出的字段与重算结论刷新各行（withValidations，#216 / #422），
// 以及将编辑结果写回 ExtractedFields
import type {
  EditedOriginals,
  ExtractedFields,
  FieldStatus,
  FieldValue,
  ReviewField,
  SourceChannel,
  ValidationCheck,
} from './types';
import { fieldNameMap, optionalSentenceKeys, reviewFieldKeys } from './field-map';
import { isOcrSource } from './ocr-source';

// 用于绕过严格类型，按 key 动态访问 ExtractedFields
type AnyFields = Record<string, unknown>;

const OPTIONAL_SENTENCE = new Set(optionalSentenceKeys);

/**
 * 字段值算缺失：null，或空白串——起诉状渲染时同样写【待补充】（complaint_renderer._is_blank）。可选句字段为空串
 * 是规则判定「不写这句」（律师清空也是），起诉状整句不写、不标【待补充】，不算缺失；为 null 仍算缺失（如违约金
 * 上限约定了但没识别出，提醒律师补）。审核表格的状态与材料面板的「值为空」提示共用这一口径
 */
export function isMissingValue(key: string, value: unknown): boolean {
  const blank = typeof value === 'string' && value.trim() === '';
  return value === null || (blank && !OPTIONAL_SENTENCE.has(key));
}

function inferStatus(key: string, value: string | number | null, src: string): FieldStatus {
  if (isMissingValue(key, value)) return 'missing';
  const s = src.toLowerCase();
  if (s.includes('冲突') || s.includes('不一致')) return 'conflict';
  // OCR/扫描来源（只看《文件名》之外的标记，#205），或后端推定值（管辖法院、合同另有利率约定）标了「待核实」
  if (isOcrSource(src) || s.includes('待核实')) return 'ocr_uncertain';
  return 'normal';
}

/** 一项校验牵涉的字段 key。台数三源不一致对应展示字段 elevator_qty（表格不单列三个来源口径） */
export function conflictKeysOf(check: ValidationCheck): string[] {
  return check.key === 'qty_consistency'
    ? [...check.related_fields, 'elevator_qty']
    : check.related_fields;
}

/** 从确定性校验结论中收集"处于冲突"的字段 key（权威冲突来源，②） */
function collectConflictKeys(validations: ValidationCheck[]): Set<string> {
  return new Set(validations.filter((v) => v.is_conflict).flatMap(conflictKeysOf));
}

/**
 * 将后端 ExtractedFields 转换为审核表格所需的 ReviewField[]。
 * validations 为确定性校验结论：命中冲突的字段状态直接置为 conflict（优先级最高，
 * 覆盖 src 文本启发式）；其余按值与出处判定：null → 缺失，出处含 OCR / 扫描（《文件名》之外）/ 待核实 → 待核实。
 */
export function buildReviewFields(
  fields: ExtractedFields,
  validations: ValidationCheck[] = [],
): ReviewField[] {
  const rows: ReviewField[] = [];
  const raw = fields as unknown as AnyFields;
  const conflictKeys = collectConflictKeys(validations);

  for (const key of reviewFieldKeys) {
    const label = fieldNameMap[key] ?? key;

    // contacts 是数组，特殊处理。
    // LLM 返回的结构不可信：条目本身、name/phone、其 value 都可能是 null 或缺失，
    // 必须防御性访问——曾因某条目 name 为 null 直接读 .value 导致审核页整页白屏
    if (key === 'contacts') {
      type LooseFieldValue = { value?: string | number | null } | null | undefined;
      type LooseContact = { name?: LooseFieldValue; phone?: LooseFieldValue } | null | undefined;
      const list = (fields.contacts ?? []) as LooseContact[];
      const parts: string[] = [];
      for (const c of list) {
        const name = c?.name?.value;
        const phone = c?.phone?.value;
        // 姓名电话都拿不到的条目没有展示价值，直接丢弃
        if (name == null && phone == null) continue;
        parts.push(`${name ?? '？'}（${phone ?? '？'}）`);
      }
      const value = parts.length > 0 ? parts.join('；') : null;
      const status: FieldStatus = conflictKeys.has(key)
        ? 'conflict'
        : value
          ? 'normal'
          : 'missing';
      rows.push({ key, label, value, src: '', status, isEditing: false });
      continue;
    }

    const fv = raw[key];
    if (!fv || typeof fv !== 'object' || !('value' in (fv as object))) continue;

    const { value, src, page, channel, source_file } = fv as {
      value: string | number | null;
      src: string;
      page?: number | null;
      channel?: SourceChannel;
      source_file?: string | null;
    };
    // 确定性冲突优先级最高（conflict > missing > ocr_uncertain > normal）
    const status: FieldStatus = conflictKeys.has(key)
      ? 'conflict'
      : inferStatus(key, value, src ?? '');
    rows.push({
      key,
      label,
      value: value !== null ? String(value) : null,
      src: src ?? '',
      page: page ?? null,
      source_file: source_file ?? null,
      channel,
      status,
      isEditing: false,
    });
  }

  return rows;
}

/** 建行后套上律师的修改（字段 key → 值）；状态仍是分析时的，由 withValidations 刷新 */
export function buildEditedRows(
  fields: ExtractedFields,
  validations: ValidationCheck[],
  edits: Record<string, string>,
): ReviewField[] {
  return buildReviewFields(fields, validations).map((r) =>
    r.key in edits ? { ...r, editedValue: edits[r.key] } : r,
  );
}

/** 检查是否所有可审核字段均为缺失状态（材料完全无法识别时使用） */
export function isAllFieldsMissing(fields: ExtractedFields): boolean {
  return buildReviewFields(fields).every((f) => f.status === 'missing');
}

/**
 * 字段表各行按当前字段（fields：系统重新推出的已换进来，见 refreshedCase，#422）与当前校验结论（律师改字段后重算的，
 * #216）刷新。值、出处、页码、状态整行换掉，不留旧值的页码与来源文件；律师改过的行也换，与材料面板显示同一个来源
 * （#480），律师的修改（editedValue）原样保留。状态用提交的字段推（applyEditMap，与生成起诉状同一份），规则同初次建表
 * （buildReviewFields）：律师改过的行出处已是「律师人工确认修改」，原出处里的「不一致」「OCR」等提示不再算，补填的
 * 缺失行显示正常、改成空白显示缺失，与起诉状的标注一致。rows 里没有的字段不新增行。
 */
export function withValidations(
  rows: ReviewField[],
  fields: ExtractedFields,
  validations: ValidationCheck[],
): ReviewField[] {
  const byKey = (f: ExtractedFields) =>
    new Map(buildReviewFields(f, validations).map((r) => [r.key, r]));
  const current = byKey(fields);
  const submitted = byKey(applyEditMap(fields, collectEdits(rows)));
  return rows.map((r) => {
    const next = current.get(r.key) ?? r;
    if (r.editedValue === undefined) return next;
    const status = submitted.get(r.key)?.status ?? r.status;
    return { ...next, editedValue: r.editedValue, status };
  });
}

/** 律师在审核页改过的字段的出处；后端按开头的「律师」二字认（lawyer_source.py） */
export const LAWYER_EDIT_SRC = '律师人工确认修改';

/**
 * 把律师的修改（字段 key → 值）写回 ExtractedFields（深拷贝）。生成起诉状（/api/generate）与审核页重算校验
 * （/api/validate）都用它组装字段，两边拿到的是同一份。联系人一栏不写回（展示串不是结构化数据）。
 */
export function applyEditMap(
  original: ExtractedFields,
  edits: Record<string, string>,
): ExtractedFields {
  const result = structuredClone(original);

  // 取到的就是 result（副本）里的字段，直接在上面改
  for (const [key, fv] of Object.entries(editedOriginals(result, edits))) {
    fv.value = edits[key];
    // 律师已人工核实修改，清除旧的 src（可能含"冲突"/"OCR"等提示词），
    // 避免这些提示原封不动地传入 /api/generate，导致起诉状里出现已解决问题的警示标记
    fv.src = LAWYER_EDIT_SRC;
  }

  return result;
}

/** 律师改过、会写回的那些字段（见 applyEditMap）在 original 里的原样：重算时带给后端，推它们的来源（#541） */
export function editedOriginals(
  original: ExtractedFields,
  edits: Record<string, string>,
): EditedOriginals {
  const raw = original as unknown as AnyFields;
  const found: EditedOriginals = {};
  for (const key of Object.keys(edits)) {
    if (key === 'contacts') continue;
    const fv = raw[key];
    if (fv && typeof fv === 'object' && 'value' in fv) found[key] = fv as FieldValue;
  }
  return found;
}

/** 表格各行里律师改过的值（字段 key → 值），由流程状态保存 */
export function collectEdits(rows: ReviewField[]): Record<string, string> {
  const edits: Record<string, string> = {};
  for (const r of rows) if (r.editedValue !== undefined) edits[r.key] = r.editedValue;
  return edits;
}
