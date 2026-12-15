// 材料页适应面板宽度（#295）：面板宽度变化后按新宽度重新计算比例；滚动条出现 / 消失这类小抖动不重画
import { describe, expect, it } from 'vitest';
import { fitScale, needsRefit } from './material-fit';

describe('fitScale', () => {
  it('页面宽度适应面板宽度（扣掉面板内边距）', () => {
    expect(fitScale(616, 600)).toBeCloseTo(1);
    expect(fitScale(316, 600)).toBeCloseTo(0.5);
  });

  it('面板太窄时按最小 200px 算，不缩成看不清', () => {
    expect(fitScale(100, 400)).toBeCloseTo(0.5);
  });
});

describe('needsRefit', () => {
  it('拖宽、拖窄、窗口缩放后宽度明显变化 → 重新适配', () => {
    expect(needsRefit(480, 586)).toBe(true);
    expect(needsRefit(586, 400)).toBe(true);
  });

  it('滚动条出现 / 消失（约 15px）或亚像素抖动 → 不重画，避免来回闪', () => {
    expect(needsRefit(480, 465)).toBe(false);
    expect(needsRefit(480, 480.4)).toBe(false);
  });

  it('还没量到宽度（0）时一律重新适配', () => {
    expect(needsRefit(0, 480)).toBe(true);
  });
});
