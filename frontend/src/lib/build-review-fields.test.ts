// 审核页字段状态：文件名含「扫描」「OCR」的文字版材料不标待核实，扫描件照样标（#205）。数据全部虚构
import { describe, expect, it } from 'vitest';
import { buildReviewFields, withValidations } from './build-review-fields';
import type { ExtractedFields, ReviewField, ValidationCheck } from './types';

function statusOf(src: string): string | undefined {
  const fields = {
    defendant_name: { value: '某某置业有限公司', src },
  } as unknown as ExtractedFields;
  return buildReviewFields(fields).find((f) => f.key === 'defendant_name')?.status;
}

describe('buildReviewFields 待核实判定', () => {
  it('文字版材料文件名含「扫描」「OCR」→ 正常', () => {
    expect(statusOf('《某项目电梯安装合同扫描件.pdf》第3页')).toBe('normal');
    expect(statusOf('《某合同(OCR).pdf》第2页')).toBe('normal');
  });

  it('扫描件（系统补了 OCR 标记）→ 待核实', () => {
    expect(statusOf('《某合同(OCR).pdf》第2页（OCR识别，请核实）')).toBe('ocr_uncertain');
    expect(statusOf('《某合同.pdf》第2页（OCR识别，请核实）')).toBe('ocr_uncertain');
  });

  it('出处写了「待核实」照旧 → 待核实', () => {
    expect(statusOf('《某合同.pdf》推定管辖法院，待核实')).toBe('ocr_uncertain');
  });
});

// 律师改字段后（#216）：字段表状态按提交的字段（applyEditMap，与生成起诉状同一份）推，与起诉状标注一致
const QTY_SRC = '按验收报告台数；与合同 6 台不一致，待核实';
const DERIVED = {
  elevator_qty: { value: 5, src: QTY_SRC },
  plaintiff_name_final: {
    value: '某某电梯工程有限公司某分公司',
    src: '按律师规则：以合同盖章页乙方名称为准；与买卖合同默认原告（总公司）「某某电梯工程有限公司」不一致，待核实',
  },
  payable_amount: { value: '894934', src: '已付 + 欠款；与合同总价 × 100% 不一致，待核实' },
  defendant_name: { value: '某某置业有限公司', src: '《合同》第1页' },
  paid_amount: { value: 638667.2, src: '《审批表》第1页（OCR识别，请核实）' },
} as unknown as ExtractedFields;

// 面板结论（后端重算所得，这里打桩）：律师在审核页定了台数
const QTY_CONFIRMED: ValidationCheck = {
  key: 'qty_consistency',
  passed: true,
  applicable: true,
  is_conflict: false,
  needs_review: true,
  message: '台数不一致：合同 6 台；验收报告 5 台。律师已确认按 5 台。',
  related_fields: [
    'elevator_qty_by_approval',
    'elevator_qty_by_contract',
    'elevator_qty_by_acceptance',
  ],
};

function statusAfter(edits: Record<string, string>, validations: ValidationCheck[] = []) {
  const rows: ReviewField[] = buildReviewFields(DERIVED, []).map((r) =>
    r.key in edits ? { ...r, editedValue: edits[r.key] } : r,
  );
  return Object.fromEntries(
    withValidations(rows, DERIVED, validations).map((r) => [r.key, r.status]),
  );
}

describe('withValidations 按修改后的字段推状态', () => {
  it('台数出处带「不一致」：律师改成 5 台后为正常，面板写「律师已确认按」（#212）', () => {
    expect(statusAfter({})['elevator_qty']).toBe('conflict');
    expect(statusAfter({ elevator_qty: '5' }, [QTY_CONFIRMED])['elevator_qty']).toBe('normal');
    expect(QTY_CONFIRMED.message).toContain('律师已确认按 5 台');
  });

  it('原告名称、应付金额等派生字段出处带「不一致」：改值后为正常', () => {
    const before = statusAfter({});
    expect(before['plaintiff_name_final']).toBe('conflict');
    expect(before['payable_amount']).toBe('conflict');
    const after = statusAfter({
      plaintiff_name_final: '某某电梯工程有限公司',
      payable_amount: '894934',
    });
    expect(after['plaintiff_name_final']).toBe('normal');
    expect(after['payable_amount']).toBe('normal');
  });

  it('改成空白显示缺失，改过的 OCR 字段显示正常', () => {
    const after = statusAfter({ defendant_name: '  ', paid_amount: '638667.2' });
    expect(after['defendant_name']).toBe('missing');
    expect(after['paid_amount']).toBe('normal');
  });

  it('没改的行仍按原规则判断', () => {
    const after = statusAfter({ defendant_name: '某某置业有限公司' });
    expect(after['elevator_qty']).toBe('conflict');
    expect(after['plaintiff_name_final']).toBe('conflict');
    expect(after['paid_amount']).toBe('ocr_uncertain');
    expect(after['defendant_name']).toBe('normal');
  });

  it('分析时值为空白串也算缺失（起诉状写【待补充】）', () => {
    const fields = { defendant_name: { value: ' ', src: '《合同》' } } as unknown as ExtractedFields;
    const row = buildReviewFields(fields).find((f) => f.key === 'defendant_name');
    expect(row?.status).toBe('missing');
  });
});
