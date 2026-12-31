// 材料清单标注：与 materialStatus 的必需 / 期望口径一致；材料类型是没认出还是律师改过
import { describe, expect, it } from 'vitest';
import {
  contractsToCheck,
  DOC_TYPE_OPTIONS,
  handoverListNote,
  materialCount,
  materialRequirement,
  typeChanged,
  typeUnrecognized,
  unrecognizedNote,
} from './materials';
import type { DocType, ParsedFile } from './types';

const material = (over: Partial<ParsedFile>): ParsedFile => ({
  filename: '虚构材料.pdf',
  identified_type: '未知',
  detected_type: '未知',
  text: '',
  is_scanned: false,
  page_count: 3,
  pages: [],
  upload_index: 0,
  ...over,
});

describe('materialRequirement', () => {
  it('审批表、合同必需，验收报告建议，其余如有', () => {
    const marks = Object.fromEntries(
      DOC_TYPE_OPTIONS.map((o) => [o.value, materialRequirement(o.value)]),
    );
    expect(marks).toEqual({
      审批表: '必需',
      合同: '必需',
      补充协议: '如有',
      验收报告: '建议',
      战略合同: '如有',
      签证报价结算资料: '如有',
      未知: '如有',
    });
  });
});

describe('材料类型：没认出、律师改过', () => {
  it.each([
    ['系统没认出', '未知', '未知', { unrecognized: true, changed: false }],
    ['律师改成「其他 / 不确定」', '验收报告', '未知', { unrecognized: false, changed: true }],
    ['没认出的由律师选了类型', '未知', '合同', { unrecognized: false, changed: true }],
    ['律师改成别的类型', '验收报告', '合同', { unrecognized: false, changed: true }],
    ['没改过', '合同', '合同', { unrecognized: false, changed: false }],
    ['没有识别记录，类型不确定', undefined, '未知', { unrecognized: true, changed: false }],
    ['没有识别记录，类型是合同', undefined, '合同', { unrecognized: false, changed: false }],
  ] as const)('%s', (_, detected_type, identified_type, expected) => {
    const m = { detected_type, identified_type };
    expect({ unrecognized: typeUnrecognized(m), changed: typeChanged(m) }).toEqual(expected);
  });
});

describe('没认出类型时的提醒', () => {
  const origin = { filename: '虚构合并文件.pdf', pages: [1, 2, 3] };
  const suggested_segments = [
    { start: 1, end: 1, type: '未知' as const },
    { start: 2, end: 3, type: '合同' as const },
  ];
  it.each<[string, Partial<ParsedFile>, string | null]>([
    [
      '多页 PDF：里面可能还合并了别的材料',
      { pleading: '起诉状' },
      '看着像起诉状，不是案件材料，建议移除；里面如果还有合同等其他材料，请先拆分',
    ],
    ['单页 PDF', { pleading: '起诉状', page_count: 1 }, '看着像起诉状，不是案件材料，建议移除'],
    [
      'Word 不能拆分',
      { pleading: '仲裁申请书', filename: '虚构仲裁申请书.docx', page_count: 1 },
      '看着像仲裁申请书，不是案件材料，建议移除',
    ],
    ['普通的没认出', { pleading: null }, '未能识别材料类型，请选择'],
    ['旧数据没有 pleading', {}, '未能识别材料类型，请选择'],
    ['律师改了类型', { pleading: '起诉状', identified_type: '合同' }, null],
    ['认出了类型', { identified_type: '合同', detected_type: '合同' }, null],
    [
      '拆出来的一份：移除会去掉整个文件',
      { pleading: '起诉状', origin },
      '看着像起诉状，不是案件材料，类型不用改',
    ],
    [
      '里面还合并了别的材料：先拆分',
      { pleading: '起诉状', suggested_segments },
      '未能识别材料类型，请选择',
    ],
  ])('%s', (_, over, expected) => {
    expect(unrecognizedNote(material(over))).toBe(expected);
  });
});

describe('标题写明是移交清单的', () => {
  const NOTE = '看着像移交清单，类型不用改';
  const SELECT = '未能识别材料类型，请选择';
  const listed = { is_handover_list: true, page_count: 1 };
  it.each<[string, Partial<ParsedFile>, { list: string | null; ask: string | null }]>([
    ['律师没改过：不叫律师选类型', listed, { list: NOTE, ask: null }],
    ['没有识别记录，按没改过算', { ...listed, detected_type: undefined }, { list: NOTE, ask: null }],
    ['律师改成别的类型', { ...listed, identified_type: '验收报告' }, { list: null, ask: null }],
    [
      '律师自己改成「其他 / 不确定」',
      { ...listed, detected_type: '验收报告' },
      { list: null, ask: null },
    ],
    ['系统说不是', { is_handover_list: false }, { list: null, ask: SELECT }],
    ['旧数据没有标记', {}, { list: null, ask: SELECT }],
  ])('%s', (_, over, { list, ask }) => {
    const m = material(over);
    expect(handoverListNote(m)).toBe(list);
    expect(unrecognizedNote(m)).toBe(ask);
    expect(typeUnrecognized(m)).toBe(ask !== null);
  });
});

describe('材料清单的份数、多份合同', () => {
  const files = (...types: DocType[]) => types.map((identified_type) => material({ identified_type }));

  it('按当前选择的类型数，没有的是 0', () => {
    const all = files('合同', '审批表', '合同', '未知');
    expect(DOC_TYPE_OPTIONS.map((o) => [o.value, materialCount(all, o.value)])).toEqual([
      ['审批表', 1],
      ['合同', 2],
      ['补充协议', 0],
      ['验收报告', 0],
      ['战略合同', 0],
      ['签证报价结算资料', 0],
      ['未知', 1],
    ]);
  });

  it('律师改过的按改后的数，拆出来的各算一份', () => {
    const origin = { filename: '虚构合并文件.pdf', pages: [1] };
    const all = [
      material({ detected_type: '合同', identified_type: '战略合同' }),
      material({ identified_type: '验收报告', origin }),
      material({ identified_type: '验收报告', origin }),
    ];
    expect(materialCount(all, '合同')).toBe(0);
    expect(materialCount(all, '战略合同')).toBe(1);
    expect(materialCount(all, '验收报告')).toBe(2);
  });

  it.each<[string, DocType[], number]>([
    ['没有材料', [], 0],
    ['一份合同', ['审批表', '合同'], 0],
    ['两份合同', ['合同', '审批表', '合同'], 2],
    ['三份合同', ['合同', '合同', '合同'], 3],
    ['战略合同、补充协议不算', ['合同', '战略合同', '补充协议'], 0],
    ['签证、报价、结算资料不算', ['合同', '签证报价结算资料', '签证报价结算资料'], 0],
  ])('要核对的合同：%s', (_, types, expected) => {
    expect(contractsToCheck(files(...types))).toBe(expected);
  });
});
