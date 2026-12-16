// 审核页右侧「材料」标签（#246）：按视图模型的输出显示上传材料的某一页，只做翻页、缩放；视图模型给了高亮框（#252）
// 时在字段所在页的命中位置叠加框，缩放时跟着页面一起变。框只用后端给的坐标，不用 PDF.js 搜文字（理由见
// lib/pdf-document.ts 的 boxesOnPage）。
// 本组件由 ReviewSidebar 动态加载（React.lazy），PDF.js 跟着它单独成 chunk，登录页、上传页不加载。
// 律师点另一个字段时回到该字段所在页；同一份材料不重新下载（PDF.js 按需分段读取）。
// 面板宽度变了（拖动分隔条、窗口缩放）按新宽度重新适配页面（#295，规则在 lib/material-fit）。
// 缺失字段（#254）先列读过 / 没读过的材料页（MissingField），律师点页码再显示那一页；原文未找到的字段在材料页上方
// 提示核对（MaterialNotice）。说明（#256：律师修改后、画框说明）由提示层 MaterialNotice 叠在内容上方，不进页面渲染；
// 派生字段只显示提示、不跳页；多份材料同等命中的按候选材料分小标签（SameHitMaterials）。
import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Loader2, Minus, Plus, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  boxesOnPage,
  openPdf,
  pageWidth,
  renderPage,
  type PdfDocument,
  type ScreenRect,
} from '@/lib/pdf-document';
import { usePanelWidth } from '@/hooks/usePanelWidth';
import { fitScale } from '@/lib/material-fit';
import {
  materialLoadErrorMessage,
  type MaterialPageView,
  type MaterialPanelView,
} from '@/lib/review-workspace';
import type { HighlightBox } from '@/lib/types';
import MaterialNotice from './MaterialNotice';
import MissingField from './MissingField';
import PanelMessage from './PanelMessage';
import SameHitMaterials from './SameHitMaterials';

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

type DocLoad =
  | { kind: 'loading' }
  | { kind: 'ok'; doc: PdfDocument }
  | { kind: 'error'; message: string };

export default function MaterialPanel({ view }: { view: MaterialPanelView }) {
  const renderPage = (p: MaterialPageView) => <MaterialViewer view={p} />;
  if (view.kind === 'page') return renderPage(view);
  // 律师修改后的「已修改为 ××」由提示层叠在上方（材料页的说明在 MaterialViewer 里同样经提示层显示）
  // key：换字段时回到读过 / 没读过页列表、回到系统所选的那份
  return (
    <MaterialNotice notes={view.notes}>
      {view.kind === 'missing' ? (
        <MissingField key={view.fieldKey} view={view} renderPage={renderPage} />
      ) : view.kind === 'same_hit' ? (
        <SameHitMaterials key={view.fieldKey} view={view} renderPage={renderPage} />
      ) : (
        <PanelMessage message={view.message} />
      )}
    </MaterialNotice>
  );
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
  return (
    <MaterialNotice notice={view.notice} notes={view.notes}>
      <PageCanvas
        key={`${view.fieldKey}:${view.page}`}
        doc={load.doc}
        startPage={view.page}
        boxes={view.boxes}
      />
    </MaterialNotice>
  );
}

function PageCanvas({
  doc,
  startPage,
  boxes,
}: {
  doc: PdfDocument;
  startPage: number;
  /** 字段所在页（startPage）上的高亮框；翻到别的页不显示 */
  boxes?: readonly HighlightBox[];
}) {
  const total = doc.numPages;
  const [page, setPage] = useState(Math.min(Math.max(startPage, 1), total));
  const [zoom, setZoom] = useState(2); // ZOOMS 下标；1 倍 = 适应面板宽度
  const [failed, setFailed] = useState(false);
  const [marks, setMarks] = useState<ScreenRect[]>([]);
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const panelWidth = usePanelWidth(boxRef);

  useEffect(() => {
    const box = boxRef.current;
    const canvas = canvasRef.current;
    if (!box || !canvas || panelWidth === 0) return;
    let cancelled = false;
    let cancelRender: (() => void) | null = null;
    setFailed(false);
    setMarks([]);
    (async () => {
      const fit = fitScale(panelWidth, await pageWidth(doc, page));
      if (cancelled) return;
      const scale = fit * ZOOMS[zoom];
      const task = await renderPage(doc, page, scale, canvas);
      cancelRender = () => task.cancel();
      if (cancelled) return task.cancel();
      await task.promise;
      // 框与页面按同一 scale 换算：缩放后重新算，位置仍对得上
      if (page === startPage && boxes?.length) {
        const rects = await boxesOnPage(doc, page, scale, boxes);
        if (cancelled) return;
        setMarks(rects);
        revealMark(box, canvas, rects[0]);
      }
    })().catch((e: unknown) => {
      if (!cancelled && (e as { name?: string })?.name !== 'RenderingCancelledException') {
        setFailed(true);
      }
    });
    return () => {
      cancelled = true;
      cancelRender?.();
    };
  }, [doc, page, zoom, startPage, boxes, panelWidth]);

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
        <div className={failed ? 'hidden' : 'relative mx-auto w-fit'}>
          <canvas
            ref={canvasRef}
            aria-label={`上传材料第 ${page} 页`}
            className="block bg-white shadow-sm"
          />
          {marks.map((r, i) => (
            <div
              key={i}
              data-testid="material-highlight"
              aria-hidden
              className="pointer-events-none absolute rounded-sm border-2 border-amber-500 bg-amber-300/25"
              style={{ left: r.left - 2, top: r.top - 2, width: r.width + 4, height: r.height + 4 }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

/**
 * 第一个框不在面板可见区域里时，只滚动面板（不滚动整页）把它移到可见处，放大后框常在可见区域外。命中多处时
 * 后端按在文字里的先后排列，滚到第一处即可，其余各处律师自己往下看
 */
function revealMark(box: HTMLElement, canvas: HTMLElement, mark: ScreenRect | undefined) {
  if (!mark) return;
  const view = box.getBoundingClientRect();
  const page = canvas.getBoundingClientRect();
  const top = page.top + mark.top;
  const left = page.left + mark.left;
  if (top < view.top || top + mark.height > view.bottom) {
    box.scrollTop += top - view.top - view.height / 3;
  }
  if (left < view.left || left + mark.width > view.right) {
    box.scrollLeft += left - view.left - 16;
  }
}
