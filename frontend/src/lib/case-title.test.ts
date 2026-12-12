// 顶栏案件标题：双方都有才拼「与」，空串按缺失处理
import { describe, expect, it } from 'vitest';
import { caseTitle } from './case-title';
import type { ExtractedFields } from './types';

const f = (v: string | null) => ({ value: v, src: '' });

describe('caseTitle', () => {
  it('原告、被告齐全时拼成「原告 与 被告」', () => {
    const fields = {
      plaintiff_name_final: f('虚构电梯有限公司'),
      defendant_name: f('虚构置业有限公司'),
      contract_no: f('XG-2024-001'),
    } as unknown as ExtractedFields;
    expect(caseTitle(fields)).toEqual({
      parties: '虚构电梯有限公司 与 虚构置业有限公司',
      contractNo: 'XG-2024-001',
    });
  });

  it('被告缺失或为空串时不拼标题', () => {
    const fields = {
      plaintiff_name_final: f('虚构电梯有限公司'),
      defendant_name: f('  '),
      contract_no: f(null),
    } as unknown as ExtractedFields;
    expect(caseTitle(fields)).toEqual({ parties: null, contractNo: null });
  });

  it('审核页改过的值优先，改成空串按缺失处理', () => {
    const fields = {
      plaintiff_name_final: f('虚构电梯有限公司'),
      defendant_name: f('虚构置业有限公司'),
      contract_no: f('XG-2024-001'),
    } as unknown as ExtractedFields;
    expect(caseTitle(fields, { defendant_name: '虚构物业有限公司', contract_no: '' })).toEqual({
      parties: '虚构电梯有限公司 与 虚构物业有限公司',
      contractNo: null,
    });
  });
});
