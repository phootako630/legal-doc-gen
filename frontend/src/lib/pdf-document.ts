// 材料面板（#246）的 PDF.js 封装：打开上传材料、把一页画到 canvas 上、把后端给的高亮框（#252）换成页面上的位置。
// 只用 PDF.js 渲染核心（pdfjs-dist），不用官方完整阅读器；只做翻页、缩放、高亮框，不做搜索、打印、下载。
//
// 本模块由材料面板（MaterialPanel）和拆分合并文件的弹窗（MaterialSplitDialog）引用，两处都是动态加载，
// 登录页、上传页的首屏构建产物不含 PDF.js。
// 用 legacy 构建：律所电脑上的浏览器内核可能较旧（如国产双核浏览器），legacy 构建兼容面更宽。
// cMap、标准字体、wasm 解码器、ICC 配置随前端打包、自托管（vite.config.ts 的 pdfjsAssets 插件），
// 不访问外部 CDN：扫描件里无嵌入字体的中文页要用 cMap 与标准字体才能正常显示。
import {
  GlobalWorkerOptions,
  PDFDataRangeTransport,
  getDocument,
  type PDFDocumentProxy,
  type PDFPageProxy,
  type RenderTask,
} from 'pdfjs-dist/legacy/build/pdf.mjs';
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url';
import type { HighlightBox } from './types';

// 带版本参数：PR #340 之前 nginx 把 .mjs 按 application/octet-stream 返回且缓存 30 天，worker 文件名按内容哈希、
// 没有变，打开过审核页的浏览器会一直用缓存里那份类型错误的副本（强制刷新也绕不过），材料面板加载失败。换个地址
// 让浏览器重新下载。缓存过期也不保证恢复（再验证得到 304 时浏览器可能沿用存着的类型），参数一直留着也无害：
// 只在 pdfjs-dist 升级、worker 文件名哈希变了时才可去掉或改值，其余情况不要改回不带参数的地址
GlobalWorkerOptions.workerSrc = `${workerUrl}?v=2`;

const ASSETS = `${import.meta.env.BASE_URL}${__PDFJS_ASSETS_DIR__}/`;

export type PdfDocument = PDFDocumentProxy;

export interface PdfLoad {
  promise: Promise<PdfDocument>;
  /** 换材料或离开审核页时取消下载、释放 worker 里的文档 */
  destroy: () => void;
}

const DOC_OPTIONS = {
  cMapUrl: `${ASSETS}cmaps/`,
  cMapPacked: true,
  standardFontDataUrl: `${ASSETS}standard_fonts/`,
  wasmUrl: `${ASSETS}wasm/`,
  iccUrl: `${ASSETS}iccs/`,
  disableAutoFetch: true,
  disableStream: true,
  isEvalSupported: false,
  enableXfa: false,
};

/** 从浏览器里的 File 按需读一段，几十 MB 的合并文件不整份读进内存。读不到时 PDF.js 自己不会知道，经 onError 告诉打开的一方 */
class LocalFileTransport extends PDFDataRangeTransport {
  constructor(
    private readonly file: File,
    private readonly onError: (reason: unknown) => void,
  ) {
    super(file.size, null);
  }

  override requestDataRange(begin: number, end: number): void {
    void this.file
      .slice(begin, end)
      .arrayBuffer()
      .then((buf) => this.onDataRange(begin, new Uint8Array(buf)), this.onError);
  }
}

/**
 * 打开律师刚选的本地 PDF（拆分合并文件时看缩略图），不经服务器。文件选好后被移走、删除或改过，浏览器就读不到了：
 * 还没打开时 promise 拒绝；打开后才读不到的，关掉文档，正在画和之后要画的页都报错（getPage 检查），已画好的不受影响
 */
export function openLocalPdf(file: File): PdfLoad {
  let fail: (reason: unknown) => void = () => undefined;
  const unreadable = new Promise<never>((_, reject) => {
    fail = reject;
  });
  const range = new LocalFileTransport(file, (reason) => {
    fail(reason);
    void task.destroy();
  });
  const task = getDocument({ range, ...DOC_OPTIONS });
  return { promise: Promise.race([task.promise, unreadable]), destroy: () => void task.destroy() };
}

/**
 * 打开材料下载接口给出的 PDF。按需分段读取（HTTP Range）：只取正在看的页，不预取整份；
 * 分段请求不计入「查看字段材料」事件（事件由选中字段时单独上报）。
 */
export function openPdf(url: string): PdfLoad {
  const task = getDocument({ url, ...DOC_OPTIONS });
  return { promise: task.promise, destroy: () => void task.destroy() };
}

/** 取一页；文档已关掉时直接报错——PDF.js 这时不会有回应，会一直等下去 */
async function getPage(doc: PdfDocument, pageNumber: number): Promise<PDFPageProxy> {
  if (doc.loadingTask.destroyed) throw new Error('PDF 已关闭');
  return doc.getPage(pageNumber);
}

/** 页面在 1 倍缩放下的宽度（CSS px），用于按面板宽度适配 */
export async function pageWidth(doc: PdfDocument, pageNumber: number): Promise<number> {
  const page = await getPage(doc, pageNumber);
  return page.getViewport({ scale: 1 }).width;
}

/**
 * 释放一页解码后的扫描图（300 dpi 的 A4 约 33 MB）：PDF.js 画完会一直留着，翻几百页就耗尽内存。画完、取消、画失败后
 * 都要调用。同一页还有别处在画时，PDF.js 等那边画完再释放。不等结果、不报错：文档可能已经关掉。
 */
export function releasePage(doc: PdfDocument, pageNumber: number): void {
  getPage(doc, pageNumber).then(
    (page) => page.cleanup(),
    () => undefined,
  );
}

/** 把第 pageNumber 页按 scale（CSS px 倍数）画到 canvas；高分屏按 devicePixelRatio 提高清晰度 */
export async function renderPage(
  doc: PdfDocument,
  pageNumber: number,
  scale: number,
  canvas: HTMLCanvasElement,
): Promise<RenderTask> {
  const page = await getPage(doc, pageNumber);
  const viewport = page.getViewport({ scale });
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.floor(viewport.width * ratio);
  canvas.height = Math.floor(viewport.height * ratio);
  canvas.style.width = `${Math.floor(viewport.width)}px`;
  canvas.style.height = `${Math.floor(viewport.height)}px`;
  return page.render({
    canvas,
    viewport,
    transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0],
  });
}

/** 高亮框在渲染出的页面上的位置（CSS px，相对 canvas 左上角） */
export interface ScreenRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

/**
 * 把后端给的高亮框（PDF 用户空间坐标）换成第 pageNumber 页按 scale 渲染时在 canvas 上的位置。与 renderPage
 * 用同一个 scale，缩放后框跟着页面一起变；页面旋转、裁剪框偏移由 PDF.js 的 viewport 换算。
 *
 * 这里只换算坐标，框的位置只认后端给的：不要改成用 PDF.js 在浏览器里搜文字找位置（看似能省掉后端那一步，
 * 其实不行）——PDF.js 与后端（PyMuPDF）提取文字的方式不同（字序、空白、连字、私有区字符），浏览器搜到的位置
 * 会和后端锚定核实过的那处原文对不上。
 */
export async function boxesOnPage(
  doc: PdfDocument,
  pageNumber: number,
  scale: number,
  boxes: readonly HighlightBox[],
): Promise<ScreenRect[]> {
  const viewport = (await getPage(doc, pageNumber)).getViewport({ scale });
  return boxes.map(({ x0, y0, x1, y1 }) => {
    // pdfjs 6 删除了 viewport.convertToViewportRectangle，用 convertToViewportPoint 分别变换两个角点后组装；
    // 两者底层都是对点做同一个 viewport.transform（旧版 convertToViewportRectangle 就是对两角分别 applyTransform），
    // 结果与升级前一致
    const [ax, ay] = viewport.convertToViewportPoint(x0, y0);
    const [bx, by] = viewport.convertToViewportPoint(x1, y1);
    return {
      left: Math.min(ax, bx),
      top: Math.min(ay, by),
      width: Math.abs(bx - ax),
      height: Math.abs(by - ay),
    };
  });
}
