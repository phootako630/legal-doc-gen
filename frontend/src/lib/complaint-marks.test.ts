// 起诉状提醒标记计数：三类标记分别计数，普通文字不计；【待补充】逐条列出是哪一栏、为什么留空（#422）
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { PreviewMarksPanel } from '@/components/preview/PreviewMarksPanel';
import {
  countComplaintMarks,
  EDITED_BUT_MISSING,
  groupMissingNotes,
  missingNotes,
  NO_MISSING_REASON,
} from './complaint-marks';
import type { MissingField } from './types';

describe('countComplaintMarks', () => {
  it('分别数出缺失、冲突、待核实', () => {
    const text = [
      '原告：⟦虚构电梯有限公司⟧，统一社会信用代码：⟦【待补充】⟧',
      '合同总价：【高亮冲突：500000 / 480000】元',
      '签约日期：⚠️ 待核实：2024年4月12日；地址：【高亮缺失：被告住所地】',
    ].join('\n');
    expect(countComplaintMarks(text)).toEqual({ missing: 2, conflict: 1, uncertain: 1 });
  });

  it('没有标记时全为 0', () => {
    expect(countComplaintMarks('民事起诉状\n此致')).toEqual({ missing: 0, conflict: 0, uncertain: 0 });
  });
});

describe('【待补充】是哪一栏、为什么留空', () => {
  const src = '文书类型由律师确定、不是仲裁申请书，系统不代为推定，请律师填写「管辖法院（辖区）」，待核实';
  const panel = (fields?: MissingField[]) =>
    renderToStaticMarkup(
      createElement(PreviewMarksPanel, {
        marks: { missing: 3, conflict: 0, uncertain: 0 },
        missing: missingNotes(fields),
      }),
    );

  it('栏目名与审核页相同，原因照后端写的出处；没写原因的不编', () => {
    expect(
      missingNotes([
        { key: 'jurisdiction_text', src },
        { key: 'contract_no', src: '' },
        { key: 'defendant_name', src: '律师人工确认修改' },
        { key: 'plaintiff_rep_label', src: '' },
        { key: 'not_a_field', src: '' },
      ]).map((n) => [n.label, n.reason]),
    ).toEqual([
      ['管辖段落', src],
      ['合同编号', NO_MISSING_REASON],
      ['被告名称', EDITED_BUT_MISSING],
      ['原告代表人称谓（法定代表人 / 负责人）', NO_MISSING_REASON],
      ['其他内容', NO_MISSING_REASON],
    ]);
  });

  it('联系人清空后没有出处：律师改过的写明改过，本来就没有的仍写没有原因', () => {
    const reasonOf = (edits: Record<string, string>) =>
      missingNotes([{ key: 'contacts', src: '' }], edits)[0].reason;
    expect(reasonOf({ contacts: '' })).toBe(EDITED_BUT_MISSING);
    expect(reasonOf({ contract_no: '1' })).toBe(NO_MISSING_REASON);
  });

  it('原因一字不差的几栏并成一条、按第一栏的先后排，原因不同的不并；栏数仍按栏计', () => {
    const fields = [
      { key: 'interest_term', src: '违约条款未取' },
      { key: 'contract_no', src: '合同没有编号' },
      { key: 'interest_rate_basis', src: '违约条款未取' },
      { key: 'contract_title', src: '违约条款未取，请核对' },
    ];
    const label = Object.fromEntries(missingNotes(fields).map((n) => [n.key, n.label]));
    expect(groupMissingNotes(missingNotes(fields))).toEqual([
      { labels: [label.interest_term, label.interest_rate_basis], reason: '违约条款未取' },
      { labels: [label.contract_no], reason: '合同没有编号' },
      { labels: [label.contract_title], reason: '违约条款未取，请核对' },
    ]);
    expect(panel(fields)).toContain('共涉及 4 栏');
  });

  it('提醒面板在「缺失」下列出；旧后端没有返回时只显示处数', () => {
    const html = panel([{ key: 'jurisdiction_text', src }]);
    expect(html).toContain('管辖段落');
    expect(html).toContain(src);
    expect(html.indexOf(src)).toBeLessThan(html.indexOf('材料或数据对不上'));
    expect(panel()).toContain('3 处');
    expect(panel()).not.toContain('共涉及');
  });
});
