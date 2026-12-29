// 拆分弹窗里的一页缩略图：点图看大图，点「从此页分开」把它定为下一份材料的首页。滚到附近才画，几百页也不卡
import { useEffect, useRef, useState } from 'react';
import { Scissors } from 'lucide-react';
import { usePdfCanvas } from '@/hooks/usePdfCanvas';
import type { PdfDocument } from '@/lib/pdf-document';
import { cn } from '@/lib/utils';

const THUMB_WIDTH = 112;

interface SplitPageThumbProps {
  doc: PdfDocument | null;
  page: number;
  selected: boolean;
  /** 已从这一页分开（或是第 1 页）：不再显示「从此页分开」 */
  isStart: boolean;
  disabled: boolean;
  onSelect: (page: number) => void;
  onSplit: (page: number) => void;
}

export function SplitPageThumb({
  doc,
  page,
  selected,
  isStart,
  disabled,
  onSelect,
  onSplit,
}: SplitPageThumbProps) {
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [near, setNear] = useState(false);
  const failed = usePdfCanvas(canvasRef, doc, page, near ? THUMB_WIDTH : 0);

  useEffect(() => {
    const box = boxRef.current;
    if (!box || near) return;
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) setNear(true);
    });
    io.observe(box);
    return () => io.disconnect();
  }, [near]);

  return (
    <div ref={boxRef} className="flex w-[120px] flex-col items-center gap-1">
      <button
        type="button"
        aria-label={`查看第 ${page} 页`}
        aria-pressed={selected}
        onClick={() => onSelect(page)}
        className={cn(
          'flex h-[166px] w-full items-center justify-center overflow-hidden rounded-sm border bg-white p-0.5 outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
          selected ? 'border-primary ring-2 ring-primary/30' : 'border-border hover:border-primary/50',
        )}
      >
        {failed && <span className="text-xs text-muted-foreground">无法显示</span>}
        <canvas ref={canvasRef} aria-hidden className={cn('block', failed && 'hidden')} />
      </button>
      <span className="text-xs text-muted-foreground tabular-nums">第 {page} 页</span>
      {isStart ? (
        <span className="h-6 text-xs leading-6 font-medium text-primary">{page === 1 ? '首页' : '已从此页分开'}</span>
      ) : (
        <button
          type="button"
          disabled={disabled}
          onClick={() => onSplit(page)}
          aria-label={`从第 ${page} 页分开`}
          className="flex h-6 items-center gap-1 rounded-sm px-1.5 text-xs text-primary outline-none hover:bg-primary/10 focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50"
        >
          <Scissors className="h-3.5 w-3.5" />
          从此页分开
        </button>
      )}
    </div>
  );
}
