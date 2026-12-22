// 拆出材料的页码换算成合并文件的页码。数据全部虚构
import { describe, expect, it } from 'vitest';
import { mergedPageOfField, mergedPageOfUrl } from './merged-page';

const merged = [
  { name: '材料(原4-5、9页).pdf', material: 'ref1', merged_name: '材料.pdf', pages: [4, 5, 9] },
  { name: '材料(原1-3页).pdf', material: null, merged_name: '材料.pdf', pages: [1, 2, 3] },
];

describe('合并文件页码', () => {
  const state = { merged_materials: merged };
  const field = (source_file: string | null, page: number | null, src = '') => ({
    source_file,
    page,
    src,
  });

  it('按材料名或材料引用换算，错放的页也对', () => {
    expect(mergedPageOfField(state, field('材料(原4-5、9页).pdf', 3))).toBe('合并文件第 9 页');
    expect(mergedPageOfUrl(merged, '/api/case/run/material/ref1', 1)).toBe('合并文件第 4 页');
  });

  it('没有唯一来源的字段、派生字段，按出处里写的第一份文件换算', () => {
    const src = '合同约定台数（《材料(原4-5、9页).pdf》第3页第1.3条）；《材料(原1-3页).pdf》第1页';
    expect(mergedPageOfField(state, field(null, 3, src))).toBe('合并文件第 9 页');
    const withType = '《材料(原1-3页).pdf｜审批表》第2页';
    expect(mergedPageOfField(state, field(null, 2, withType))).toBe('合并文件第 2 页');
    const other = '《检验报告.pdf》第1页；《材料(原1-3页).pdf》第1页';
    expect(mergedPageOfField(state, field(null, 1, other))).toBeNull();
  });

  it('没拆过的材料、没定到材料或页码时不显示', () => {
    expect(mergedPageOfField(state, field('合同.pdf', 3))).toBeNull();
    expect(mergedPageOfField(state, field(null, 3, '按律师规则'))).toBeNull();
    expect(mergedPageOfField(state, field('材料(原1-3页).pdf', null))).toBeNull();
    expect(mergedPageOfField({}, field('材料(原1-3页).pdf', 1))).toBeNull();
    expect(mergedPageOfField(state, field('材料(原1-3页).pdf', 8))).toBeNull();
    expect(mergedPageOfUrl(undefined, '/x/ref1', 1)).toBeNull();
  });
});
