// 审核表格的字段分组：审核字段按律师核对的顺序分成当事人 / 合同与金额 / 付款与违约条款 / 管辖与文书；
// 以及哪些字段需处理、「只看需处理的」筛选列哪些行（attentionView，#216）
import type { FieldStatus, ReviewField } from './types';

export interface FieldGroup {
  title: string;
  rows: ReviewField[];
}

const PARTY_KEYS = new Set([
  'plaintiff_name_final',
  'plaintiff_credit_code',
  'plaintiff_person_in_charge',
  'plaintiff_address',
  'plaintiff_phone',
  'defendant_name',
  'defendant_credit_code',
  'defendant_legal_rep',
  'defendant_address',
  'defendant_address_ref',
  'contacts',
  'contract_party_a',
  'contract_party_b',
]);

const CLAUSE_KEYS = new Set([
  'payment_cite_location',
  'payment_cite_text',
  'payment_clause_location',
  'payment_clause_summary',
  'payment_clause_text',
  'breach_interest_clause_location',
  'breach_clause_text',
  'interest_term',
  'breach_interest_rate_text',
  'interest_rate_basis',
  'penalty_cap',
  'penalty_amount',
  'penalty_daily_text',
  'penalty_start_date',
  'penalty_until_date',
  'warranty_period',
  'warranty_expiry_sentence',
]);

const JURISDICTION_KEYS = new Set([
  'document_kind',
  'dispute_clause_location',
  'dispute_clause_text',
  'project_site',
  'delivery_place',
  'contract_sign_place',
  'contract_sign_place_cover',
  'install_address',
  'court_district',
  'jurisdiction_text',
  'arbitration_institution',
  'addressee',
]);

const GROUP_TITLES = ['当事人', '合同与金额', '付款与违约条款', '管辖与文书'] as const;

function groupOf(key: string): (typeof GROUP_TITLES)[number] {
  if (PARTY_KEYS.has(key)) return '当事人';
  if (CLAUSE_KEYS.has(key)) return '付款与违约条款';
  if (JURISDICTION_KEYS.has(key)) return '管辖与文书';
  // 合同编号、台数、金额、质保金、移交等，以及以后新增未归类的字段
  return '合同与金额';
}

/** 按组归类，组内保持原有顺序；没有字段的组不返回 */
export function groupReviewFields(rows: ReviewField[]): FieldGroup[] {
  const byTitle = new Map<string, ReviewField[]>(GROUP_TITLES.map((t) => [t, []]));
  for (const r of rows) byTitle.get(groupOf(r.key))?.push(r);
  return GROUP_TITLES.map((title) => ({ title, rows: byTitle.get(title) ?? [] })).filter(
    (g) => g.rows.length > 0,
  );
}

/**
 * 按状态判断是否需律师处理（缺失、冲突、待核实都算）。
 * 供只有状态、没有行的地方用，如按 key 查分析时的状态。
 */
export function statusNeedsAttention(status: FieldStatus): boolean {
  return status !== 'normal';
}

/** 按行判断是否需律师处理：取 row.status 转给 statusNeedsAttention */
export function needsAttention(row: ReviewField): boolean {
  return statusNeedsAttention(row.status);
}

/** 「只看需处理的」开关与表格要列的行 */
export interface AttentionView {
  /** 当前需处理的字段数（开关文字里的 N） */
  attentionCount: number;
  /** 是否显示开关：有需处理的字段，或开关正勾着（勾着时始终给律师取消的入口） */
  showToggle: boolean;
  /** 表格列出的行 */
  listed: ReviewField[];
}

/**
 * 筛选据以保留行的状态（字段 key → 状态）：初始为分析时的；刷新后（#422）才变成需处理的行也记进来，它再刷新成正常时
 * 留在原处，不然律师正在改的这一行会从「只看需处理的」里消失、输入丢失。没有新变成需处理的行时返回原来那份。
 */
export function keepAttention(
  kept: ReadonlyMap<string, FieldStatus>,
  shown: ReviewField[],
): ReadonlyMap<string, FieldStatus> {
  const turned = shown.filter(
    (r) => needsAttention(r) && !statusNeedsAttention(kept.get(r.key) ?? 'normal'),
  );
  if (turned.length === 0) return kept;
  return new Map([...kept, ...turned.map((r) => [r.key, r.status] as const)]);
}

/**
 * 「只看需处理的」（#216：律师改字段后状态会随重算变化）。勾着时列出曾经需处理的（分析时或刷新后，见 keepAttention）、
 * 当前需处理的、律师改过的三者之并：律师改正冲突后行留在原处、显示正常，不会在编辑时消失，也不会因冲突清零变成空表。
 * 曾经的状态按字段 key 查。N 取当前需处理的数目，已改正的行不算。
 */
export function attentionView(
  shown: ReviewField[],
  keptStatusByKey: ReadonlyMap<string, FieldStatus>,
  onlyAttention: boolean,
): AttentionView {
  const attentionCount = shown.filter(needsAttention).length;
  const keep = (r: ReviewField) =>
    needsAttention(r) ||
    statusNeedsAttention(keptStatusByKey.get(r.key) ?? 'normal') ||
    r.editedValue !== undefined;
  return {
    attentionCount,
    showToggle: attentionCount > 0 || onlyAttention,
    listed: onlyAttention ? shown.filter(keep) : shown,
  };
}
