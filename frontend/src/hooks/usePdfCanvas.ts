// 把 PDF 的一页按给定宽度画到 canvas 上（拆分弹窗的缩略图与预览共用）；页、宽度变了或卸载时取消上一次绘制
import { useEffect, useState, type RefObject } from 'react';
import { pageWidth, renderPage, type PdfDocument } from '@/lib/pdf-document';

/** width 为 0 时先不画（还没滚到可见处、容器宽度未知）；返回是否画失败 */
export function usePdfCanvas(
  canvasRef: RefObject<HTMLCanvasElement | null>,
  doc: PdfDocument | null,
  page: number,
  width: number,
): boolean {
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!doc || !canvas || width === 0) return;
    let cancelled = false;
    let cancelRender: (() => void) | null = null;
    setFailed(false);
    (async () => {
      const scale = width / (await pageWidth(doc, page));
      if (cancelled) return;
      const task = await renderPage(doc, page, scale, canvas);
      cancelRender = () => task.cancel();
      if (cancelled) return task.cancel();
      await task.promise;
    })().catch(() => {
      if (!cancelled) setFailed(true);
    });
    return () => {
      cancelled = true;
      cancelRender?.();
    };
  }, [canvasRef, doc, page, width]);
  return failed;
}
