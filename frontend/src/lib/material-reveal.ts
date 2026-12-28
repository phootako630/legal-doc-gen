// 点选字段后让原文高亮落在律师看得见的地方：算材料框、外层滚动面板各要往下滚多少（PDF 页与 Word 文字共用）。
// 窗口矮时材料框的下半截会被外层面板挡住（FieldHeading），所以按「材料框与面板的交集」判断看不看得见，不能只看材料框。

/** 上下边界，三者用同一坐标系（取自 getBoundingClientRect） */
export interface VerticalSpan {
  top: number;
  bottom: number;
}

export interface RevealInput {
  /** 材料框：PDF 页、Word 文字自己的滚动框 */
  box: VerticalSpan;
  /** 外层滚动面板 */
  panel: VerticalSpan;
  /** 要露出来的高亮 */
  mark: VerticalSpan;
  /** 材料框还能往下滚多少 */
  boxRoom: number;
}

/** 露出不到这么高（约两行）时律师本来就要先滚面板，不再按露出的部分算 */
const MIN_VISIBLE = 40;
/** 滚面板时高亮下方留的空 */
const PANEL_GAP = 8;

/**
 * 高亮已经整个看得见时都不滚；否则只滚材料框，让高亮的开头落在露出部分的上三分之一处。
 * 例外是高亮在材料末尾、材料框滚到底也进不了露出的部分：这时才滚面板，只补差的那一段。不滚的话律师看到的是没有
 * 高亮的半页原文，容易看错行；代价是标题条会被推上去一截。
 */
export function revealScroll({ box, panel, mark, boxRoom }: RevealInput): {
  box: number;
  panel: number;
} {
  const shown = { top: Math.max(box.top, panel.top), bottom: Math.min(box.bottom, panel.bottom) };
  const clipped = shown.bottom - shown.top < box.bottom - box.top;
  const tooSmall = clipped && shown.bottom - shown.top < MIN_VISIBLE;
  const view = tooSmall ? box : shown;
  if (mark.top >= view.top && mark.bottom <= view.bottom) return { box: 0, panel: 0 };
  const wanted = mark.top - view.top - (view.bottom - view.top) / 3;
  const byBox = Math.min(wanted, boxRoom);
  if (!clipped || tooSmall) return { box: byBox, panel: 0 };
  const below = mark.bottom - byBox + PANEL_GAP - panel.bottom;
  return { box: byBox, panel: Math.max(0, Math.min(below, wanted - byBox)) };
}
