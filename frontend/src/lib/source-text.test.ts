// 来源说明里的英文字段名换成中文名，律师看到的各处都换。数据全部虚构
import { describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { FieldRow } from '@/components/review/FieldRow';
import { groupAttention, SCANNED_REASON } from './attention-list';
import { buildReviewFields } from './build-review-fields';
import { missingNotes } from './complaint-marks';
import { fieldNameMap } from './field-map';
import { panelFieldSource } from './review-workspace';
import { sourceText } from './source-text';
import type { CaseState, ExtractedFields } from './types';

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

  const shown = `材料中只有合同地址，见 ${REF}`;
  const fields = { defendant_address: { value: null, src } } as unknown as ExtractedFields;
  const rows = buildReviewFields(fields);

  it('审核页字段表：这一行留着原文，显示时才换', () => {
    const field = rows.find((r) => r.key === 'defendant_address')!;
    expect(field).toMatchObject({ src, status: 'missing' });
    const html = renderToStaticMarkup(
      createElement(FieldRow, { field, onSave: () => {}, isEven: true, selected: false, onSelect: () => {} }),
    );
    expect(html).toContain(shown);
    expect(html).not.toContain('defendant_address_ref');
  });

  it('材料面板标题条、「需处理」清单', () => {
    const caseState = { run_id: 'a'.repeat(32), extracted_fields: fields } as unknown as CaseState;
    expect(panelFieldSource({ caseState, edits: {}, selectedKey: 'defendant_address' })).toBe(shown);
    expect(groupAttention(rows, [], null).missing.map((i) => i.reason)).toContain(shown);
  });

  it('归组按原来的来源：中文名里的「归纳」不算另有疑问，仍并进「从扫描件识别」那一条', () => {
    const scanned = (page: string) => ({ value: '虚构内容', src: `《虚构合同.pdf》${page}（OCR识别，请核实）` });
    const { verify } = groupAttention(
      buildReviewFields({
        contract_no: scanned('第1页'),
        payment_clause_text: scanned('第3页，见 payment_clause_summary'),
      } as unknown as ExtractedFields),
      [],
      null,
    );
    expect(verify.map((i) => [i.reason, i.rows.map((r) => r.key)])).toEqual([
      [SCANNED_REASON, ['contract_no', 'payment_clause_text']],
    ]);
  });

  it('预览页「缺失」的原因', () => {
    expect(missingNotes([{ key: 'defendant_address', src }])[0].reason).toBe(shown);
  });
});
