// 审核页右侧「材料」标签（#246）：按视图模型的输出显示上传材料的某一页，只做翻页、缩放；视图模型给了高亮框（#252）
// 时在字段所在页的命中位置叠加框，缩放时跟着页面一起变。框只用后端给的坐标，不用 PDF.js 搜文字（理由见
// lib/pdf-document.ts 的 boxesOnPage）。
// 本组件由 ReviewSidebar 动态加载（React.lazy），PDF.js 跟着它单独成 chunk，登录页、上传页不加载。
// 律师点另一个字段时回到该字段所在页；同一份材料不重新下载（PDF.js 按需分段读取）。
// 面板宽度变了（拖动分隔条、窗口缩放）按新宽度重新适配页面（#295，规则在 lib/material-fit）。
// 材料页以外的内容（缺失字段、冲突来源、多份同等命中、只显示提示）由 PanelContent 显示，点开的页回到这里渲染。
// 原文未找到的提示（#254）与说明（#256：律师修改后、画框说明）由提示层 MaterialNotice 叠在页面上方，不进页面渲染。
// 顶部标题条注明当前字段、它的值与状态（panelFieldLabel / panelFieldValue / panelFieldStatus），律师看 PDF 时
// 不会跟丢是哪个字段的出处。
// Word 材料（#247）不是 PDF：MaterialViewer 改为显示系统读出的文字（WordText），同样放在 MaterialNotice 下面。
import { useEffect, useRef, useState } from 'react';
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
  panelFieldLabel,
  type MaterialPageView,
  type MaterialPanelView,
} from '@/lib/review-workspace';
import { mergedPageOfUrl } from '@/lib/merged-page';
import type { FieldStatus, HighlightBox, MergedMaterial } from '@/lib/types';
import { MaterialLoadError, MaterialLoading } from './MaterialLoadStatus';
import FieldHeading from './FieldHeading';
import MaterialNotice from './MaterialNotice';
import MaterialPageToolbar from './MaterialPageToolbar';
import PanelContent from './PanelContent';
import WordText from './WordText';

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

type DocLoad =
  | { kind: 'loading' }
  | { kind: 'ok'; doc: PdfDocument }
  | { kind: 'error'; message: string };

type MaterialPanelProps = {
  view: MaterialPanelView;
  fieldValue: string | null;
  /** 标题条字段名旁的状态小标（与左侧字段表这一行相同）；不出标时为 null */
  fieldStatus: FieldStatus | null;
  /** 从合并文件拆出的材料：页码旁注明是合并文件的第几页（lib/merged-page） */
  merged?: MergedMaterial[];
};

export default function MaterialPanel({
  view,
  fieldValue,
  fieldStatus,
  merged,
}: MaterialPanelProps) {
  const content =
    view.kind === 'page' ? (
      <MaterialViewer view={view} merged={merged} />
    ) : (
      <PanelContent view={view} renderPage={(p) => <MaterialViewer view={p} merged={merged} />} />
    );
  const label = panelFieldLabel(view);
  if (!label) return content;
  return (
    <FieldHeading label={label} value={fieldValue} status={fieldStatus}>
      {content}
    </FieldHeading>
  );
}

interface MaterialViewerProps {
  view: MaterialPageView;
  merged?: MergedMaterial[];
}

function MaterialViewer({ view, merged }: MaterialViewerProps) {
  if (!view.word) return <PdfViewer view={view} merged={merged} />;
  return (
    <MaterialNotice notice={view.notice} notes={view.notes}>
      <WordText url={view.materialUrl} word={view.word} />
    </MaterialNotice>
  );
}

function PdfViewer({ view, merged }: MaterialViewerProps) {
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

  if (load.kind === 'loading') return <MaterialLoading />;
  if (load.kind === 'error') return <MaterialLoadError message={load.message} />;
  // key：换字段时重置到该字段所在页
  return (
    <MaterialNotice notice={view.notice} notes={view.notes}>
      <PageCanvas
        key={`${view.fieldKey}:${view.page}`}
        doc={load.doc}
        startPage={view.page}
        boxes={view.boxes}
        mergedPage={(p) => mergedPageOfUrl(merged, view.materialUrl, p)}
      />
    </MaterialNotice>
  );
}

function PageCanvas({
  doc,
  startPage,
  boxes,
  mergedPage,
}: {
  doc: PdfDocument;
  startPage: number;
  /** 字段所在页（startPage）上的高亮框；翻到别的页不显示 */
  boxes?: readonly HighlightBox[];
  mergedPage: (page: number) => string | null;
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
      <MaterialPageToolbar
        page={page}
        total={total}
        mergedNote={mergedPage(page)}
        onPage={setPage}
        zoomPercent={Math.round(ZOOMS[zoom] * 100)}
        onZoomOut={zoom > 0 ? () => setZoom(zoom - 1) : undefined}
        onZoomIn={zoom < ZOOMS.length - 1 ? () => setZoom(zoom + 1) : undefined}
      />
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
