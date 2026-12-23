// 材料面板顶部的工具条：翻页、缩放；从合并文件拆出的材料在页码旁注明是合并文件的第几页
import { ChevronLeft, ChevronRight, Minus, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface MaterialPageToolbarProps {
  page: number;
  total: number;
  /** 「合并文件第 N 页」；材料没拆过时为 null */
  mergedNote: string | null;
  onPage: (page: number) => void;
  zoomPercent: number;
  /** 到头了不传，按钮停用 */
  onZoomOut?: () => void;
  onZoomIn?: () => void;
}

export default function MaterialPageToolbar({
  page,
  total,
  mergedNote,
  onPage,
  zoomPercent,
  onZoomOut,
  onZoomIn,
}: MaterialPageToolbarProps) {
  return (
    <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
      <div className="flex items-center gap-1">
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="上一页"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft />
        </Button>
        <span className="tabular-nums">
          材料第 {page} 页 / 共 {total} 页{mergedNote && `（${mergedNote}）`}
        </span>
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="下一页"
          disabled={page >= total}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight />
        </Button>
      </div>
      <div className="flex items-center gap-1">
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="缩小"
          disabled={!onZoomOut}
          onClick={onZoomOut}
        >
          <Minus />
        </Button>
        <span className="w-10 text-center tabular-nums">{zoomPercent}%</span>
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="放大"
          disabled={!onZoomIn}
          onClick={onZoomIn}
        >
          <Plus />
        </Button>
      </div>
    </div>
  );
}
