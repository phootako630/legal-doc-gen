// 审核工作区字段表与材料面板之间的分隔条（#257）：鼠标拖动或聚焦后按 ← / → 调整材料面板宽度，
// 松手（或按键）后把宽度写回浏览器本地。宽度计算在 lib/review-layout，这里只管指针与键盘事件。
import { useRef } from 'react';
import { dragSidebarWidth, nudgeSidebarWidth } from '@/lib/review-layout';

interface PanelSplitterProps {
  /** 当前材料面板宽度（已按容器收拢） */
  width: number;
  min: number;
  max: number;
  /** 拖动中：只更新显示 */
  onResize: (width: number) => void;
  /** 拖动结束 / 按键：更新并保存 */
  onCommit: (width: number) => void;
}

export function PanelSplitter({ width, min, max, onResize, onCommit }: PanelSplitterProps) {
  const drag = useRef<{ startX: number; startWidth: number; last: number } | null>(null);
  const clamp = (w: number) => Math.max(min, Math.min(w, max));

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault(); // 不在拖动时选中字段表里的文字
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { startX: e.clientX, startWidth: width, last: width };
  };

  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    d.last = clamp(dragSidebarWidth(d.startWidth, d.startX, e.clientX));
    onResize(d.last);
  };

  const onPointerEnd = () => {
    const d = drag.current;
    if (!d) return;
    drag.current = null;
    if (d.last !== d.startWidth) onCommit(d.last);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const next = nudgeSidebarWidth(width, e.key);
    if (next === null) return;
    e.preventDefault();
    e.stopPropagation(); // 不让方向键再被页面的字段切换处理
    onCommit(clamp(next));
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="拖动调整字段表与材料面板的宽度"
      aria-valuenow={Math.round(width)}
      aria-valuemin={min}
      aria-valuemax={max}
      title="拖动调整宽度"
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerEnd}
      onPointerCancel={onPointerEnd}
      onKeyDown={onKeyDown}
      className="group flex w-3 shrink-0 cursor-col-resize touch-none items-center justify-center rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <div className="h-12 w-1 rounded-full bg-border transition-colors group-hover:bg-primary/60 group-active:bg-primary" />
    </div>
  );
}
