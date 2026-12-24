// 起诉状全文里的提醒标记计数（预览页右侧面板用），口径与 complaint-paragraph.ts 的着色一致：
// 缺失 =【待补充】或旧版【高亮缺失：…】，冲突 =【高亮冲突：…】，待核实 = ⚠️ 待核实：…
export interface ComplaintMarks {
  missing: number;
  conflict: number;
  uncertain: number;
}

const count = (text: string, re: RegExp) => (text.match(re) ?? []).length;

export function countComplaintMarks(text: string): ComplaintMarks {
  return {
    // 渲染器输出【待补充】，【高亮缺失：…】为旧版标记（兼容保留）
    missing: count(text, /【待补充】|【高亮缺失：[^】]*】/g),
    conflict: count(text, /【高亮冲突：[^】]*】/g),
    uncertain: count(text, /⚠️\s*待核实[：:]/g),
  };
}
