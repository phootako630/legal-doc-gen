// 材料面板宽度（#295）：跟踪容器宽度，只在变化明显时更新（needsRefit），页面据此重新适配；
// 拖动分隔条途中的小幅抖动、滚动条出现 / 消失不逐像素重画。
import { useLayoutEffect, useState, type RefObject } from 'react';
import { needsRefit } from '@/lib/material-fit';

/** 返回 0 表示还没量到宽度 */
export function usePanelWidth(ref: RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setWidth((w) => (needsRefit(w, el.clientWidth) ? el.clientWidth : w));
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}
