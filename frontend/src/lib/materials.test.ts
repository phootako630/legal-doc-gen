// 材料清单标注：与 materialStatus 的必需 / 期望口径一致；材料类型是没认出还是律师改过
import { describe, expect, it } from 'vitest';
import { DOC_TYPE_OPTIONS, materialRequirement, typeChanged, typeUnrecognized } from './materials';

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
