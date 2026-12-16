// 材料页适应面板宽度（#295）：「100%」= 页面宽度适应材料面板宽度。面板宽度会变（拖动分隔条、窗口缩放、
// 抽屉与并排切换），变化明显时按新宽度重新适配；滚动条出现 / 消失这类小抖动不重画，免得页面来回闪。

/** 面板内边距（p-2 两侧）：页面不贴边 */
const PANEL_PADDING = 16;
/** 页面最窄 200px：面板再窄也不缩成看不清 */
const MIN_PAGE_WIDTH = 200;
/** 宽度变化达到这个值才重画：滚动条宽约 15px，键盘调分隔条一步 16px */
const REFIT_THRESHOLD = 16;

/** 缩放 100% 时的渲染比例：面板可用宽度 / PDF 页宽 */
export function fitScale(panelWidth: number, pageWidth: number): number {
  return Math.max(panelWidth - PANEL_PADDING, MIN_PAGE_WIDTH) / pageWidth;
}

/** 与上次适配时的面板宽度相比，是否要按新宽度重画 */
export function needsRefit(fittedWidth: number, currentWidth: number): boolean {
  if (fittedWidth <= 0) return true;
  return Math.abs(currentWidth - fittedWidth) >= REFIT_THRESHOLD;
}
