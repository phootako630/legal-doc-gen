// 「查看字段材料」事件的上报时机（#244 统计用，只带字段 key）：点击选中立即报；键盘 ↑ / ↓ 切换后要在字段上停留
// 约 1 秒才报，按键经过的字段不计（#258 维护者决定第 4 点）。#244 按字段统计「点开过材料页 / 点开后被修改」和
// 「静默错误中律师点开过材料页的占比」，连按 ↓ 翻过去的字段若都算点开过，两项都会被抬高。
// 是不是新的一次由 review-workspace.selectField 判断，这里只管什么时候报。

/** 键盘切换后要停留多久才算律师看过这个字段的材料 */
export const KEYBOARD_DWELL_MS = 1000;

/** 选中字段的方式：鼠标点击，或键盘 ↑ / ↓ 切换 */
export type SelectVia = 'click' | 'keyboard';

export interface MaterialViewReporter {
  /**
   * 选中字段后调用。reportField 为 selectField 给出的待报字段（null 表示再点已选中的字段，不算新的一次）。
   * 任何一次新的选中都先取消还在计时的键盘上报。
   */
  selected: (key: string, reportField: string | null, via: SelectVia) => void;
  /** 离开审核页（组件卸载）时取消还在计时的上报 */
  dispose: () => void;
}

export function createMaterialViewReporter(report: (field: string) => void): MaterialViewReporter {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let pendingKey: string | null = null;

  const cancel = () => {
    if (timer !== null) clearTimeout(timer);
    timer = null;
    pendingKey = null;
  };

  return {
    selected(key, reportField, via) {
      const wasPending = pendingKey === key;
      cancel();
      if (via === 'click') {
        // 键盘切过来还没满 1 秒就点了这个字段：律师明确在看它，立即报
        const field = reportField ?? (wasPending ? key : null);
        if (field) report(field);
        return;
      }
      if (!reportField) return;
      pendingKey = key;
      timer = setTimeout(() => {
        timer = null;
        pendingKey = null;
        report(reportField);
      }, KEYBOARD_DWELL_MS);
    },
    dispose: cancel,
  };
}
