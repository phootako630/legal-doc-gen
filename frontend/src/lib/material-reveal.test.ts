// 点选字段后高亮要落在律师看得见的地方：矮窗口里材料框的下半截被外层面板挡住，按露出的部分算
import { describe, expect, it } from 'vitest';
import { revealScroll, type RevealInput } from './material-reveal';

/** 材料框 300～500（高 200）；panelBottom 是外层面板的下边界，markTop 是高亮的上边界 */
const input = (panelBottom: number, markTop: number, over: Partial<RevealInput> = {}) => ({
  box: { top: 300, bottom: 500 },
  panel: { top: 100, bottom: panelBottom },
  mark: { top: markTop, bottom: markTop + 14 },
  boxRoom: 1000,
  ...over,
});

describe('材料框全露在外面', () => {
  it('高亮已在框里 → 不滚', () => {
    expect(revealScroll(input(500, 480))).toEqual({ box: 0, panel: 0 });
  });

  it('高亮在框外 → 滚到框的上三分之一处，往上滚同样算', () => {
    expect(revealScroll(input(500, 900)).box).toBeCloseTo(600 - 200 / 3);
    expect(revealScroll(input(500, 200)).box).toBeCloseTo(-100 - 200 / 3);
  });

  it('高亮在材料末尾 → 材料框滚到底就看得见，不滚面板', () => {
    expect(revealScroll(input(500, 900, { boxRoom: 420 }))).toEqual({ box: 420, panel: 0 });
  });
});

describe('材料框下半截被面板挡住（露出 300～390）', () => {
  it('高亮在露出的部分里 → 不滚', () => {
    expect(revealScroll(input(390, 340))).toEqual({ box: 0, panel: 0 });
  });

  it('高亮在框里、但在被挡住的那截 → 滚材料框，落在露出部分的上三分之一处', () => {
    expect(revealScroll(input(390, 395))).toEqual({ box: 65, panel: 0 });
    expect(revealScroll(input(390, 380))).toEqual({ box: 50, panel: 0 }); // 只露出上半行也算看不见
  });

  it('高亮比露出的部分还高 → 开头看得见，不滚面板', () => {
    const mark = { top: 700, bottom: 900 };
    expect(revealScroll(input(390, 0, { mark }))).toEqual({ box: 370, panel: 0 });
  });

  it('高亮在材料末尾、材料框滚到底仍被挡住 → 面板只补差的那一段', () => {
    // 材料框滚 420 后高亮在 470～484，面板再滚 102，高亮下边离面板下边 8px
    expect(revealScroll(input(390, 890, { boxRoom: 420 }))).toEqual({ box: 420, panel: 102 });
  });

  it('材料末尾的高亮比露出的部分还高 → 面板滚到开头在上三分之一处为止，不把开头推出去', () => {
    const mark = { top: 760, bottom: 910 };
    expect(revealScroll(input(390, 0, { mark, boxRoom: 420 }))).toEqual({ box: 420, panel: 10 });
  });
});

describe('材料框几乎露不出来', () => {
  it.each([320, 300, 250])('面板下边界在 %i → 按整个材料框算，不滚面板', (panelBottom) => {
    expect(revealScroll(input(panelBottom, 480))).toEqual({ box: 0, panel: 0 });
    const far = revealScroll(input(panelBottom, 900));
    expect(far.box).toBeCloseTo(600 - 200 / 3);
    expect(far.panel).toBe(0);
  });
});
