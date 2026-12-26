// 审核工作区布局（#257）：跟踪网页可用宽度所在的档位；材料面板宽度从浏览器本地读出、按容器宽度收拢、拖动后写回。
// 审核页与取回案件时的骨架（CaseSkeleton）共用，两边的分栏位置才一致
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  MIN_SIDEBAR_WIDTH,
  MIN_TABLE_WIDTH,
  SPLITTER_WIDTH,
  clampSidebarWidth,
  defaultSidebarWidth,
  layoutTier,
  loadSidebarWidth,
  saveSidebarWidth,
  type LayoutTier,
} from '@/lib/review-layout';

/** 网页可用宽度（CSS px，与 CSS 媒体查询同口径）所在档位，窗口缩放、浏览器缩放时跟着变 */
export function useLayoutTier(): LayoutTier {
  const [tier, setTier] = useState<LayoutTier>(() => layoutTier(window.innerWidth));
  useEffect(() => {
    const onResize = () => setTier(layoutTier(window.innerWidth));
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);
  return tier;
}

/** 隐私模式等情况下访问 localStorage 本身会抛错 */
function browserStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** 律师调过的材料面板宽度：null 表示没调过（按档位用默认宽度）；commit 写回浏览器本地 */
function useStoredSidebarWidth() {
  const [width, setWidth] = useState<number | null>(() => loadSidebarWidth(browserStorage()));
  const commit = useCallback((next: number) => {
    setWidth(next);
    saveSidebarWidth(browserStorage(), next);
  }, []);
  return { width, setWidth, commit };
}

/** 材料面板现在该多宽、最宽能到多少；rowRef 挂在两栏的外框上，用来量容器宽度 */
export function useSidebarWidth(tier: LayoutTier) {
  const rowRef = useRef<HTMLDivElement>(null);
  const [rowWidth, setRowWidth] = useState(0);
  const { width: stored, setWidth, commit } = useStoredSidebarWidth();

  // 绘制前量出容器宽度，避免先按 0 宽收拢再跳回
  useLayoutEffect(() => {
    const el = rowRef.current;
    if (!el) return;
    setRowWidth(el.clientWidth);
    const observer = new ResizeObserver(() => setRowWidth(el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const width = clampSidebarWidth(stored ?? defaultSidebarWidth(tier), rowWidth);
  const max = Math.max(MIN_SIDEBAR_WIDTH, rowWidth - MIN_TABLE_WIDTH - SPLITTER_WIDTH);
  return { rowRef, width, max, setWidth, commit };
}
