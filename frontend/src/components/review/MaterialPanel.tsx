// 审核页右侧「材料」标签（#246）：按视图模型的输出显示上传材料的某一页，只做翻页、缩放；视图模型给了高亮框（#252）
// 时在字段所在页的命中位置叠加框，缩放时跟着页面一起变。框只用后端给的坐标，不用 PDF.js 搜文字（理由见
// lib/pdf-document.ts 的 boxesOnPage）。
// 本组件由 ReviewSidebar 动态加载（React.lazy），PDF.js 跟着它单独成 chunk，登录页、上传页不加载。
// 律师点另一个字段时回到该字段所在页；同一份材料不重新下载（PDF.js 按需分段读取）。
// 面板宽度变了（拖动分隔条、窗口缩放）按新宽度重新适配页面（#295，规则在 lib/material-fit）。
// 材料页以外的内容（缺失字段、冲突来源、多份同等命中、只显示提示）由 PanelContent 显示，点开的页回到这里渲染。
// 原文未找到的提示（#254）与说明（#256：律师修改后、画框说明）由提示层 MaterialNotice 叠在页面上方，不进页面渲染；
// 材料加载中、加载失败时也显示（#469）。
// 顶部标题条注明当前字段、它的值、状态与来源说明（panelFieldLabel / panelFieldValue / panelFieldStatus /
// panelFieldSource），律师看 PDF 时不会跟丢是哪个字段的出处，也看得到为什么待核实。
// Word 材料（#247）不是 PDF：MaterialViewer 改为显示系统读出的文字（WordText），同样放在 MaterialNotice 下面。
import { useEffect, useRef, useState } from 'react';
import {
  boxesOnPage,
  pageWidth,
  renderPage,
  type PdfDocument,
  type ScreenRect,
} from '@/lib/pdf-document';
import { usePanelWidth } from '@/hooks/usePanelWidth';
import { usePdfDocument } from '@/hooks/usePdfDocument';
import { fitScale } from '@/lib/material-fit';
import { revealScroll } from '@/lib/material-reveal';
import {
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

type MaterialPanelProps = {
  view: MaterialPanelView;
  fieldValue: string | null;
  /** 标题条字段名旁的状态小标（与左侧字段表这一行相同）；不出标时为 null */
  fieldStatus: FieldStatus | null;
  /** 标题条上的来源说明全文（与左侧「来源」一栏同一份）；不显示时为 null */
  fieldSource: string | null;
  /** 从合并文件拆出的材料：页码旁注明是合并文件的第几页（lib/merged-page） */
  merged?: MergedMaterial[];
};

export default function MaterialPanel({
  view,
  fieldValue,
  fieldStatus,
  fieldSource,
  merged,
}: MaterialPanelProps) {
  const renderPage = (page: MaterialPageView, source?: string) => (
    <MaterialViewer view={page} source={source} merged={merged} />
  );
  const content =
    view.kind === 'page' ? renderPage(view) : <PanelContent view={view} renderPage={renderPage} />;
  const label = panelFieldLabel(view);
  if (!label) return content;
  return (
    <FieldHeading label={label} value={fieldValue} status={fieldStatus} source={fieldSource}>
      {content}
    </FieldHeading>
  );
}

interface MaterialViewerProps {
  view: MaterialPageView;
  /** 冲突字段当前切到的来源（ConflictSources 给）；其余情形不给 */
  source?: string;
  merged?: MergedMaterial[];
}

/**
 * 提示层套在材料外面：加载中、加载失败、读完时提示都在，读完时不把翻页栏和材料页往下推（#469）。
 * key 用材料地址：换材料时整个重来，不拿新字段的页码、标记去套还没换掉的旧材料。同一份材料换字段、换来源时不重新
 * 下载，只按 target 回到新的位置；改值不改变 target，律师翻到的页、滚到的位置都留着（#473）
 */
function MaterialViewer({ view, source = '', merged }: MaterialViewerProps) {
  const { materialUrl, word } = view;
  const target = `${view.fieldKey}:${source}:${view.page}`;
  return (
    <MaterialNotice notice={view.notice} notes={view.notes}>
      {word ? (
        <WordText key={materialUrl} url={materialUrl} word={word} target={target} />
      ) : (
        <PdfViewer key={materialUrl} view={view} target={target} merged={merged} />
      )}
    </MaterialNotice>
  );
}

function PdfViewer({
  view,
  target,
  merged,
}: {
  view: MaterialPageView;
  target: string;
  merged?: MergedMaterial[];
}) {
  const load = usePdfDocument(view.materialUrl);
  if (load.kind === 'loading') return <MaterialLoading />;
  if (load.kind === 'error') return <MaterialLoadError message={load.message} />;
  return (
    <PageCanvas
      key={target}
      doc={load.doc}
      startPage={view.page}
      boxes={view.boxes}
      mergedPage={(p) => mergedPageOfUrl(merged, view.materialUrl, p)}
    />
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
  // 按内容比较框：改别的字段后重算，会给这个字段换上内容相同的新定位，不能因此重画、把律师滚开的页拉回框处（#473）
  const boxesKey = JSON.stringify(boxes ?? []);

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
      const shown = JSON.parse(boxesKey) as HighlightBox[];
      if (page === startPage && shown.length) {
        const rects = await boxesOnPage(doc, page, scale, shown);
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
  }, [doc, page, zoom, startPage, boxesKey, panelWidth]);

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
        <p className="text-xs text-muted-foreground">这一项在材料第 {startPage} 页</p>
      )}
      <div ref={boxRef} className="min-h-50 flex-1 basis-0 overflow-auto rounded-lg border border-border bg-muted/30 p-2">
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
 * 第一个框看不见时滚到可见处，不滚动整页（怎样算看得见、上下滚多少见 lib/material-reveal），放大后框常在可见区域外。
 * 命中多处时后端按在文字里的先后排列，滚到第一处即可，其余各处律师自己往下看
 */
function revealMark(box: HTMLElement, canvas: HTMLElement, mark: ScreenRect | undefined) {
  if (!mark) return;
  const panel = box.closest('[data-material-scroller]') ?? box;
  const view = box.getBoundingClientRect();
  const page = canvas.getBoundingClientRect();
  const top = page.top + mark.top;
  const left = page.left + mark.left;
  const span = { top, bottom: top + mark.height };
  const boxRoom = box.scrollHeight - box.clientHeight - box.scrollTop;
  const move = revealScroll({ box: view, panel: panel.getBoundingClientRect(), mark: span, boxRoom });
  box.scrollTop += move.box;
  panel.scrollTop += move.panel;
  if (left < view.left || left + mark.width > view.right) {
    box.scrollLeft += left - view.left - 16;
  }
}
