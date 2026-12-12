// 起诉状提醒标记计数：三类标记分别计数，普通文字不计
import { describe, expect, it } from 'vitest';
import { countComplaintMarks } from './complaint-marks';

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
