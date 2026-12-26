// 按地址打开一份上传材料的 PDF，给出加载中 / 读完 / 失败三种状态。地址不变时不重新下载；换材料、离开时取消下载。
// 引用 PDF.js，只给动态加载的材料面板用，免得把它带进首屏构建产物（见 lib/pdf-document）
import { useEffect, useState } from 'react';
import { openPdf, type PdfDocument } from '@/lib/pdf-document';
import { materialLoadErrorMessage } from '@/lib/review-workspace';

export type PdfLoadState =
  | { kind: 'loading' }
  | { kind: 'ok'; doc: PdfDocument }
  | { kind: 'error'; message: string };

export function usePdfDocument(url: string): PdfLoadState {
  const [load, setLoad] = useState<PdfLoadState>({ kind: 'loading' });
  useEffect(() => {
    setLoad({ kind: 'loading' });
    const pdf = openPdf(url);
    let alive = true;
    pdf.promise.then(
      (doc) => alive && setLoad({ kind: 'ok', doc }),
      (e: unknown) => alive && setLoad({ kind: 'error', message: materialLoadErrorMessage(e) }),
    );
    return () => {
      alive = false;
      pdf.destroy();
    };
  }, [url]);
  return load;
}
