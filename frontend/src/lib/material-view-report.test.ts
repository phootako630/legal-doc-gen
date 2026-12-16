// 「查看字段材料」上报时机（#258 维护者决定第 4 点）：点击立即报；键盘切换停留约 1 秒才报，按键经过的字段不计
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { KEYBOARD_DWELL_MS, createMaterialViewReporter } from './material-view-report';

describe('createMaterialViewReporter', () => {
  let reported: string[];
  let reporter: ReturnType<typeof createMaterialViewReporter>;

  beforeEach(() => {
    vi.useFakeTimers();
    reported = [];
    reporter = createMaterialViewReporter((field) => reported.push(field));
  });
  afterEach(() => {
    reporter.dispose();
    vi.useRealTimers();
  });

  it('停留约 1 秒', () => {
    expect(KEYBOARD_DWELL_MS).toBe(1000);
  });

  it('点击选中新字段 → 立即报一次', () => {
    reporter.selected('contract_no', 'contract_no', 'click');
    expect(reported).toEqual(['contract_no']);
  });

  it('再点已选中的字段（不是新的一次）→ 不报', () => {
    reporter.selected('contract_no', null, 'click');
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS * 2);
    expect(reported).toEqual([]);
  });

  it('键盘切到字段，停留不足 1 秒 → 不报', () => {
    reporter.selected('contract_no', 'contract_no', 'keyboard');
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS - 1);
    expect(reported).toEqual([]);
  });

  it('键盘切到字段，停满 1 秒 → 报一次，之后不再重复报', () => {
    reporter.selected('contract_no', 'contract_no', 'keyboard');
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS);
    expect(reported).toEqual(['contract_no']);
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS * 5);
    expect(reported).toEqual(['contract_no']);
  });

  it('1 秒内又切到下一个字段 → 取消上一个，经过的字段不计', () => {
    reporter.selected('plaintiff_name', 'plaintiff_name', 'keyboard');
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS - 100);
    reporter.selected('contract_no', 'contract_no', 'keyboard');
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS - 100);
    reporter.selected('total_amount', 'total_amount', 'keyboard');
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS);
    expect(reported).toEqual(['total_amount']);
  });

  it('键盘切过去还没满 1 秒就点击别的字段 → 取消键盘那一次，点击的立即报', () => {
    reporter.selected('contract_no', 'contract_no', 'keyboard');
    reporter.selected('total_amount', 'total_amount', 'click');
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS * 2);
    expect(reported).toEqual(['total_amount']);
  });

  it('键盘切过去还没满 1 秒就点击同一字段 → 立即报一次，不再等计时', () => {
    reporter.selected('contract_no', 'contract_no', 'keyboard');
    reporter.selected('contract_no', null, 'click');
    expect(reported).toEqual(['contract_no']);
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS * 2);
    expect(reported).toEqual(['contract_no']);
  });

  it('dispose（离开审核页、组件卸载）→ 取消还在计时的上报', () => {
    reporter.selected('contract_no', 'contract_no', 'keyboard');
    reporter.dispose();
    vi.advanceTimersByTime(KEYBOARD_DWELL_MS * 2);
    expect(reported).toEqual([]);
  });
});
