// 拆分弹窗右侧的大图：扫描件的标题在缩略图上看不清，律师在这里逐页翻看，确定从哪一页分开
import { useRef } from 'react';
import { ChevronLeft, ChevronRight, Scissors } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { usePanelWidth } from '@/hooks/usePanelWidth';
import { usePdfCanvas } from '@/hooks/usePdfCanvas';
import type { PdfDocument } from '@/lib/pdf-document';

const PADDING = 16; // 容器左右内边距

interface SplitPagePreviewProps {
  doc: PdfDocument | null;
  /** 文件打不开时的说明 */
  loadError: string | null;
  page: number;
  total: number;
  isStart: boolean;
  disabled: boolean;
  onPage: (page: number) => void;
  onSplit: (page: number) => void;
}

export function SplitPagePreview({
  doc,
  loadError,
  page,
  total,
  isStart,
  disabled,
  onPage,
  onSplit,
}: SplitPagePreviewProps) {
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const width = Math.max(usePanelWidth(boxRef) - PADDING, 0);
  const failed = usePdfCanvas(canvasRef, doc, page, width);
  const message = loadError ?? (failed ? `第 ${page} 页无法显示` : null);
  const opening = !doc && !message;

  return (
    <div className="flex min-h-0 min-w-0 flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Button variant="outline" size="icon-sm" aria-label="上一页" disabled={page <= 1}
            onClick={() => onPage(page - 1)}>
            <ChevronLeft />
          </Button>
          <span className="tabular-nums">第 {page} 页 / 共 {total} 页</span>
          <Button variant="outline" size="icon-sm" aria-label="下一页" disabled={page >= total}
            onClick={() => onPage(page + 1)}>
            <ChevronRight />
          </Button>
        </div>
        <Button variant="outline" size="sm" disabled={isStart || disabled} onClick={() => onSplit(page)}>
          <Scissors className="h-3.5 w-3.5" />
          {isStart && page > 1 ? '已从这一页分开' : '从这一页分开'}
        </Button>
      </div>
      <div
        ref={boxRef}
        className="min-h-0 flex-1 overflow-x-hidden overflow-y-scroll rounded-lg border border-border bg-muted/30 p-2"
      >
        {message && <p className="py-10 text-center text-sm text-muted-foreground">{message}</p>}
        {/* 按 A4 的比例占位 */}
        {opening && <Skeleton role="status" aria-label="正在打开文件" className="aspect-[1/1.414]" />}
        <canvas
          ref={canvasRef}
          aria-label={`第 ${page} 页`}
          className={message || opening ? 'hidden' : 'block bg-white shadow-sm'}
        />
      </div>
    </div>
  );
}
