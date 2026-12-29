// 来源说明里的英文字段名换成中文名，律师看到的各处都换。数据全部虚构
import { describe, expect, it } from 'vitest';
import { buildReviewFields } from './build-review-fields';
import { missingNotes } from './complaint-marks';
import { fieldNameMap } from './field-map';
import { sourceText } from './source-text';
import type { ExtractedFields } from './types';

const REF = `「${fieldNameMap.defendant_address_ref}」`;

describe('sourceText', () => {
  it('字段名换成中文名，紧贴的引号不重复', () => {
    expect(sourceText('无工商材料，见defendant_address_ref')).toBe(`无工商材料，见${REF}`);
    expect(sourceText('已填入 `defendant_address_ref`。')).toBe(`已填入 ${REF}。`);
    expect(sourceText('已填入「defendant_address_ref」')).toBe(`已填入${REF}`);
  });

  it('文件名、不是字段名的英文、更长标识里的一段都不动', () => {
    for (const src of [
      '《contract_no.pdf》第2页（OCR识别，请核实）',
      '合同中 VGE 型号 constructor',
      'my_contract_no2',
      '',
    ]) {
      expect(sourceText(src)).toBe(src);
    }
  });
});

describe('律师看到的来源没有英文字段名', () => {
  const src = '材料中只有合同地址，见 defendant_address_ref';

  it('审核页字段表；状态仍按原来的来源判断，存的来源不改', () => {
    const fields = { defendant_address: { value: null, src } } as unknown as ExtractedFields;
    const row = buildReviewFields(fields).find((r) => r.key === 'defendant_address');
    expect(row).toMatchObject({ src: `材料中只有合同地址，见 ${REF}`, status: 'missing' });
    expect(fields.defendant_address?.src).toBe(src);
  });

  it('预览页「缺失」的原因', () => {
    expect(missingNotes([{ key: 'defendant_address', src }])[0].reason).toBe(
      `材料中只有合同地址，见 ${REF}`,
    );
  });
});
