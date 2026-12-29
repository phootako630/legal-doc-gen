// 【原型，勿合并】把需处理的字段按原因归组：分不清本案合同的合成一件事，其余按 冲突 / 缺失 / 待核实，来源文字相同的合成一条
import { needsAttention } from '@/lib/field-groups';
import type { ReviewField, ValidationCheck } from '@/lib/types';

/** 与后端 derived_fields.CONTRACT_UNCLEAR_HINT 同一句；正式做时应由后端给结构化标记，不靠文字判断 */
const CONTRACT_UNCLEAR = '材料里有多份合同，分不清哪一份是本案合同';

export interface ReasonItem {
  rows: ReviewField[];
  reason: string;
}

export interface AttentionGroups {
  total: number;
  unclear: { contracts: string[]; why: string; rows: ReviewField[] } | null;
  conflicts: { messages: string[]; items: ReasonItem[] };
  missing: ReasonItem[];
  verify: { messages: string[]; items: ReasonItem[] };
  passed: string[];
  skipped: string[];
}

function byReason(rows: ReviewField[]): ReasonItem[] {
  const items = new Map<string, ReasonItem>();
  for (const r of rows) {
    const reason = r.src.replace(/^按律师规则：/, '');
    const item = items.get(reason || r.key) ?? { rows: [], reason };
    item.rows.push(r);
    items.set(reason || r.key, item);
  }
  return [...items.values()];
}

export function attentionGroups(rows: ReviewField[], checks: ValidationCheck[]): AttentionGroups {
  const todo = rows.filter(needsAttention);
  const unclearRows = todo.filter((r) => r.status !== 'conflict' && r.src.includes(CONTRACT_UNCLEAR));
  const rest = todo.filter((r) => !unclearRows.includes(r));
  const detail = unclearRows
    .map((r) => /本案合同：((?:《[^》]+》、?)+)（([^）]+)）/.exec(r.src))
    .find((m) => m !== null);
  const of = (status: ReviewField['status']) => rest.filter((r) => r.status === status);
  return {
    total: todo.length,
    unclear: unclearRows.length
      ? { contracts: detail?.[1].match(/《[^》]+》/g) ?? [], why: detail?.[2] ?? '', rows: unclearRows }
      : null,
    conflicts: { messages: checks.filter((c) => c.is_conflict).map((c) => c.message), items: byReason(of('conflict')) },
    missing: byReason(of('missing')),
    verify: {
      messages: checks.filter((c) => c.applicable && c.passed && c.needs_review).map((c) => c.message),
      items: byReason(of('ocr_uncertain')),
    },
    passed: checks.filter((c) => c.applicable && c.passed && !c.needs_review).map((c) => c.message),
    skipped: checks.filter((c) => !c.applicable && !c.passed).map((c) => c.message),
  };
}
