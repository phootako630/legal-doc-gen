// 「只看需处理的」（#216）：律师改字段后状态随重算变化，筛选不卡住、不出空表、改过的行不消失。数据全部虚构
import { describe, expect, it } from 'vitest';
import { buildReviewFields, withValidations } from './build-review-fields';
import { attentionView, keepAttention } from './field-groups';
import type { ExtractedFields, FieldStatus, ReviewField, ValidationCheck } from './types';

const AMOUNT_KEYS = ['total_amount', 'paid_amount', 'unpaid_amount'];
const amount = (conflict: boolean): ValidationCheck => ({
  key: 'amount_reconcile',
  passed: !conflict,
  applicable: true,
  is_conflict: conflict,
  needs_review: false,
  message: conflict ? '金额勾稽不一致' : '金额勾稽通过',
  related_fields: AMOUNT_KEYS,
});

const FIELDS = {
  plaintiff_name_final: { value: '某某电梯工程有限公司', src: '《审批表》' },
  defendant_name: { value: '某某置业有限公司', src: '《合同》' },
  total_amount: { value: 900000, src: '《审批表》' },
  paid_amount: { value: 600000, src: '《审批表》' },
  unpaid_amount: { value: 300000, src: '《审批表》' },
  contacts: [
    { name: { value: '张三', src: '《合同》' }, phone: { value: '13800000000', src: '《合同》' } },
  ],
} as unknown as ExtractedFields;

function edit(rows: ReviewField[], key: string, value: string): ReviewField[] {
  return rows.map((r) => (r.key === key ? { ...r, editedValue: value } : r));
}

function initialOf(rows: ReviewField[]): Map<string, FieldStatus> {
  return new Map(rows.map((r) => [r.key, r.status]));
}

describe('attentionView', () => {
  it('A：只有金额冲突，勾选后改正最后一处，开关仍在、可以退出，三行留在原处', () => {
    const initial = buildReviewFields(FIELDS, [amount(true)]);
    const before = attentionView(initial, initialOf(initial), true);
    expect(before.attentionCount).toBe(3);
    expect(before.listed.map((r) => r.key)).toEqual(AMOUNT_KEYS);

    const rows = edit(initial, 'unpaid_amount', '300000');
    const after = attentionView(
      withValidations(rows, FIELDS, [amount(false)]),
      initialOf(initial),
      true,
    );
    expect(after.attentionCount).toBe(0); // N 只算当前需处理的
    expect(after.showToggle).toBe(true);
    expect(after.listed.map((r) => [r.key, r.status])).toEqual(
      AMOUNT_KEYS.map((k) => [k, 'normal']),
    );
    // 退出筛选后列出全部行，开关随之消失（已无需处理的）
    const off = attentionView(
      withValidations(rows, FIELDS, [amount(false)]),
      initialOf(initial),
      false,
    );
    expect(off.listed).toHaveLength(initial.length);
    expect(off.showToggle).toBe(false);
  });

  it('B：分析时无需处理，改出冲突、勾选、再改正，不出空表', () => {
    const initial = buildReviewFields(FIELDS, [amount(false)]);
    const init = initialOf(initial);
    expect(attentionView(initial, init, false).showToggle).toBe(false);

    const broken = edit(initial, 'unpaid_amount', '1');
    const conflict = attentionView(withValidations(broken, FIELDS, [amount(true)]), init, false);
    expect(conflict.attentionCount).toBe(3);
    expect(conflict.showToggle).toBe(true);

    const fixed = edit(broken, 'unpaid_amount', '300000');
    const view = attentionView(withValidations(fixed, FIELDS, [amount(false)]), init, true);
    expect(view.showToggle).toBe(true);
    expect(view.listed.map((r) => r.key)).toEqual(['unpaid_amount']);
  });

  it('C：律师改过的行在筛选里仍列出；没改、被连带改正的行不列', () => {
    const withMissing = {
      ...FIELDS,
      defendant_name: { value: null, src: '' },
    } as unknown as ExtractedFields;
    const initial = buildReviewFields(withMissing, [amount(false)]);
    const rows = edit(edit(initial, 'unpaid_amount', '1'), 'unpaid_amount', '300000');
    const view = attentionView(
      withValidations(rows, withMissing, [amount(false)]),
      initialOf(initial),
      true,
    );
    expect(view.listed.map((r) => r.key)).toEqual(['defendant_name', 'unpaid_amount']);
    expect(view.attentionCount).toBe(1);
  });

  it('不勾选时列出全部行', () => {
    const initial = buildReviewFields(FIELDS, [amount(true)]);
    const view = attentionView(initial, initialOf(initial), false);
    expect(view.listed).toEqual(initial);
    expect(view.showToggle).toBe(true);
  });

  it('分析时状态按 key 查，不依赖行的顺序', () => {
    const initial = buildReviewFields(FIELDS, [amount(true)]);
    const shuffled = [...withValidations(initial, FIELDS, [amount(false)])].reverse();
    const view = attentionView(shuffled, initialOf(initial), true);
    expect(view.listed.map((r) => r.key).sort()).toEqual([...AMOUNT_KEYS].sort());
  });
});

describe('keepAttention', () => {
  it('刷新后才变成需处理的行记下来，再刷新成正常时仍列出；没有新变化时返回原来那份', () => {
    const initial = buildReviewFields(FIELDS, [amount(false)]);
    const init = initialOf(initial);
    expect(keepAttention(init, initial)).toBe(init);

    const broken = withValidations(initial, FIELDS, [amount(true)]);
    const kept = keepAttention(init, broken);
    expect([...kept].filter(([, s]) => s === 'conflict').map(([k]) => k)).toEqual(AMOUNT_KEYS);
    expect(init.get('total_amount')).toBe('normal');
    expect(keepAttention(kept, broken)).toBe(kept);

    const fixed = withValidations(initial, FIELDS, [amount(false)]);
    expect(attentionView(fixed, keepAttention(kept, fixed), true).listed.map((r) => r.key)).toEqual(
      AMOUNT_KEYS,
    );
  });
});
