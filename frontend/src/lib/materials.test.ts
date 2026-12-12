// 材料清单标注：与 materialStatus 的必需 / 期望口径一致
import { describe, expect, it } from 'vitest';
import { DOC_TYPE_OPTIONS, materialRequirement } from './materials';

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
      未知: '如有',
    });
  });
});
