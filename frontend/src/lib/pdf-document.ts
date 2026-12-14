// 材料面板（#246）的 PDF.js 封装：打开上传材料、把一页画到 canvas 上。只用 PDF.js 渲染核心（pdfjs-dist），
// 不用官方完整阅读器；只做翻页、缩放，不做搜索、打印、下载。
//
// 本模块只由材料面板（MaterialPanel，审核页动态加载）引用，登录页、上传页的构建产物不含 PDF.js。
// 用 legacy 构建：律所电脑上的浏览器内核可能较旧（如国产双核浏览器），legacy 构建兼容面更宽。
// cMap、标准字体、wasm 解码器、ICC 配置随前端打包、自托管（vite.config.ts 的 pdfjsAssets 插件），
// 不访问外部 CDN：扫描件里无嵌入字体的中文页要用 cMap 与标准字体才能正常显示。
import {
  GlobalWorkerOptions,
  getDocument,
  type PDFDocumentProxy,
  type RenderTask,
} from 'pdfjs-dist/legacy/build/pdf.mjs';
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url';

GlobalWorkerOptions.workerSrc = workerUrl;

const ASSETS = `${import.meta.env.BASE_URL}${__PDFJS_ASSETS_DIR__}/`;

export type PdfDocument = PDFDocumentProxy;

export interface PdfLoad {
  promise: Promise<PdfDocument>;
  /** 换材料或离开审核页时取消下载、释放 worker 里的文档 */
  destroy: () => void;
}

/**
 * 打开材料下载接口给出的 PDF。按需分段读取（HTTP Range）：只取正在看的页，不预取整份；
 * 分段请求不计入「查看字段材料」事件（事件由选中字段时单独上报）。
 */
export function openPdf(url: string): PdfLoad {
  const task = getDocument({
    url,
    cMapUrl: `${ASSETS}cmaps/`,
    cMapPacked: true,
    standardFontDataUrl: `${ASSETS}standard_fonts/`,
    wasmUrl: `${ASSETS}wasm/`,
    iccUrl: `${ASSETS}iccs/`,
    disableAutoFetch: true,
    disableStream: true,
    isEvalSupported: false,
    enableXfa: false,
  });
  return { promise: task.promise, destroy: () => void task.destroy() };
}

/** 页面在 1 倍缩放下的宽度（CSS px），用于按面板宽度适配 */
export async function pageWidth(doc: PdfDocument, pageNumber: number): Promise<number> {
  const page = await doc.getPage(pageNumber);
  return page.getViewport({ scale: 1 }).width;
}

/** 把第 pageNumber 页按 scale（CSS px 倍数）画到 canvas；高分屏按 devicePixelRatio 提高清晰度 */
export async function renderPage(
  doc: PdfDocument,
  pageNumber: number,
  scale: number,
  canvas: HTMLCanvasElement,
): Promise<RenderTask> {
  const page = await doc.getPage(pageNumber);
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
