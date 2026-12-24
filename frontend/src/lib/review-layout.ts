// 审核工作区布局（#257）：按网页可用宽度（CSS px）分三档，分隔条拖动时材料面板宽度的计算与浏览器本地保存。
// 预览页也按这个分档，在 drawer 档把左侧导航收成图标栏（App.tsx）。
// 按 CSS px 而不按设备分档：Windows 笔记本常开 125% / 150% 缩放，1920 物理像素的屏幕在 150% 下只有 1280 CSS px。

/** wide ≥1600：并排；compact 1280–1599：并排、左侧导航收成图标栏；drawer <1280：材料面板改为右侧抽屉 */
export type LayoutTier = 'wide' | 'compact' | 'drawer';

export function layoutTier(viewportWidth: number): LayoutTier {
  if (viewportWidth >= 1600) return 'wide';
  if (viewportWidth >= 1280) return 'compact';
  return 'drawer';
}

/** 材料面板最窄：再窄 PDF 页面看不清 */
export const MIN_SIDEBAR_WIDTH = 360;
/** 字段表最窄：保证「字段 / 值 / 出处」三列可读 */
export const MIN_TABLE_WIDTH = 560;
/** 分隔条本身占的宽度（含两侧间距） */
export const SPLITTER_WIDTH = 12;
/** 键盘调整分隔条的步长 */
const NUDGE_STEP = 16;

export const SIDEBAR_WIDTH_KEY = 'review-workspace.sidebar-width';

export function defaultSidebarWidth(tier: LayoutTier): number {
  return tier === 'wide' ? 640 : 480;
}

/** 按当前容器宽度收拢：律师在宽屏上拖宽的值，到窄屏上不把字段表挤没（存的值不改，回到宽屏仍生效） */
export function clampSidebarWidth(width: number, containerWidth: number): number {
  if (!Number.isFinite(width)) return MIN_SIDEBAR_WIDTH;
  const max = containerWidth - MIN_TABLE_WIDTH - SPLITTER_WIDTH;
  return Math.max(MIN_SIDEBAR_WIDTH, Math.min(width, max));
}

/** 材料面板在分隔条右侧：分隔条往左拖（clientX 变小）面板变宽 */
export function dragSidebarWidth(startWidth: number, startX: number, currentX: number): number {
  return startWidth + (startX - currentX);
}

/** 键盘调整分隔条（←→，与拖动方向一致）；其他键返回 null，交给页面原有处理 */
export function nudgeSidebarWidth(width: number, key: string): number | null {
  if (key === 'ArrowLeft') return width + NUDGE_STEP;
  if (key === 'ArrowRight') return width - NUDGE_STEP;
  return null;
}

type WidthStorage = Pick<Storage, 'getItem' | 'setItem'>;

/** 读律师上次调过的宽度；没存过、值不对、浏览器禁用本地存储都返回 null（用默认宽度） */
export function loadSidebarWidth(storage: Pick<Storage, 'getItem'> | null): number | null {
  try {
    const raw = storage?.getItem(SIDEBAR_WIDTH_KEY);
    if (!raw) return null;
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? n : null;
  } catch {
    return null;
  }
}

/** 保存失败（隐私模式、配额满）不影响页面，只是下次打开回到默认宽度 */
export function saveSidebarWidth(storage: WidthStorage | null, width: number): void {
  try {
    storage?.setItem(SIDEBAR_WIDTH_KEY, String(Math.round(width)));
  } catch {
    // 忽略：宽度只是便利设置
  }
}
