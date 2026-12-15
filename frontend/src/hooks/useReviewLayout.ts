// 审核工作区布局（#257）：跟踪网页可用宽度所在的档位；材料面板宽度从浏览器本地读出、拖动后写回。
import { useCallback, useEffect, useState } from 'react';
import {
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
export function useStoredSidebarWidth() {
  const [width, setWidth] = useState<number | null>(() => loadSidebarWidth(browserStorage()));
  const commit = useCallback((next: number) => {
    setWidth(next);
    saveSidebarWidth(browserStorage(), next);
  }, []);
  return { width, setWidth, commit };
}
