// 审核页右侧「材料」标签（#246）：按视图模型的输出显示上传材料的某一页，只做翻页、缩放。
// 本组件由 ReviewSidebar 动态加载（React.lazy），PDF.js 跟着它单独成 chunk，登录页、上传页不加载。
// 律师点另一个字段时回到该字段所在页；同一份材料不重新下载（PDF.js 按需分段读取）。
import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Loader2, Minus, Plus, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { openPdf, pageWidth, renderPage, type PdfDocument } from '@/lib/pdf-document';
import {
  materialLoadErrorMessage,
  type MaterialPageView,
  type MaterialPanelView,
} from '@/lib/review-workspace';

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

type DocLoad =
  | { kind: 'loading' }
  | { kind: 'ok'; doc: PdfDocument }
  | { kind: 'error'; message: string };

export default function MaterialPanel({ view }: { view: MaterialPanelView }) {
  if (view.kind === 'empty') {
    return (
      <div className="flex h-full min-h-40 items-center justify-center px-4 text-center text-sm text-muted-foreground">
        {view.message}
      </div>
    );
  }
  return <MaterialViewer view={view} />;
}

function MaterialViewer({ view }: { view: MaterialPageView }) {
  const [load, setLoad] = useState<DocLoad>({ kind: 'loading' });
  useEffect(() => {
    setLoad({ kind: 'loading' });
    const pdf = openPdf(view.materialUrl);
    let alive = true;
    pdf.promise.then(
      (doc) => alive && setLoad({ kind: 'ok', doc }),
      (e: unknown) => alive && setLoad({ kind: 'error', message: materialLoadErrorMessage(e) }),
    );
    return () => {
      alive = false;
      pdf.destroy();
    };
  }, [view.materialUrl]);

  if (load.kind === 'loading') {
    return (
      <div className="flex h-40 items-center justify-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载上传材料…
      </div>
    );
  }
  if (load.kind === 'error') {
    return (
      <div className="flex h-40 items-center justify-center gap-2 px-4 text-sm text-status-missing">
        <TriangleAlert className="h-4 w-4 shrink-0" />
        {load.message}
      </div>
    );
  }
  // key：换字段时重置到该字段所在页
  return <PageCanvas key={`${view.fieldKey}:${view.page}`} doc={load.doc} startPage={view.page} />;
}

function PageCanvas({ doc, startPage }: { doc: PdfDocument; startPage: number }) {
  const total = doc.numPages;
  const [page, setPage] = useState(Math.min(Math.max(startPage, 1), total));
  const [zoom, setZoom] = useState(2); // ZOOMS 下标；1 倍 = 适应面板宽度
  const [failed, setFailed] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const box = boxRef.current;
    const canvas = canvasRef.current;
    if (!box || !canvas) return;
    let cancelled = false;
    let cancelRender: (() => void) | null = null;
    setFailed(false);
    (async () => {
      const fit = Math.max(box.clientWidth - 16, 200) / (await pageWidth(doc, page));
      if (cancelled) return;
      const task = await renderPage(doc, page, fit * ZOOMS[zoom], canvas);
      cancelRender = () => task.cancel();
      if (cancelled) return task.cancel();
      await task.promise;
    })().catch((e: unknown) => {
      if (!cancelled && (e as { name?: string })?.name !== 'RenderingCancelledException') {
        setFailed(true);
      }
    });
    return () => {
      cancelled = true;
      cancelRender?.();
    };
  }, [doc, page, zoom]);

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
        <div className="flex items-center gap-1">
          <Button variant="outline" size="icon-sm" aria-label="上一页" disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}>
            <ChevronLeft />
          </Button>
          <span className="tabular-nums">材料第 {page} 页 / 共 {total} 页</span>
          <Button variant="outline" size="icon-sm" aria-label="下一页" disabled={page >= total}
            onClick={() => setPage((p) => p + 1)}>
            <ChevronRight />
          </Button>
        </div>
        <div className="flex items-center gap-1">
          <Button variant="outline" size="icon-sm" aria-label="缩小" disabled={zoom <= 0}
            onClick={() => setZoom((z) => z - 1)}>
            <Minus />
          </Button>
          <span className="w-10 text-center tabular-nums">{Math.round(ZOOMS[zoom] * 100)}%</span>
          <Button variant="outline" size="icon-sm" aria-label="放大" disabled={zoom >= ZOOMS.length - 1}
            onClick={() => setZoom((z) => z + 1)}>
            <Plus />
          </Button>
        </div>
      </div>
      {page !== startPage && (
        <p className="text-xs text-muted-foreground">字段定位在材料第 {startPage} 页</p>
      )}
      <div ref={boxRef} className="min-h-0 flex-1 overflow-auto rounded-md border bg-muted/30 p-2">
        {failed && (
          <p className="py-10 text-center text-sm text-status-missing">材料第 {page} 页显示失败</p>
        )}
        <canvas
          ref={canvasRef}
          aria-label={`上传材料第 ${page} 页`}
          className={failed ? 'hidden' : 'mx-auto block bg-white shadow-sm'}
        />
      </div>
    </div>
  );
}
