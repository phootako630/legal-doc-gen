// 上传、拆分途中和之后要告诉律师的：拆分弹窗、上传进度、出错、哪些文件处理失败、哪些同名改了名。上传页、补充材料页共用
import { Suspense, lazy } from 'react';
import { Notice } from '@/components/layout/Notice';
import type { useMaterialSplit } from '@/hooks/useMaterialSplit';
import type { useMaterialUpload } from '@/hooks/useMaterialUpload';
import { UploadProgressPanel } from './UploadProgressPanel';

// PDF.js 只在律师点「拆分」后才下载
const MaterialSplitDialog = lazy(() => import('./MaterialSplitDialog'));

interface UploadFeedbackProps {
  upload: ReturnType<typeof useMaterialUpload>;
  split: ReturnType<typeof useMaterialSplit>;
}

export function UploadFeedback({ upload, split }: UploadFeedbackProps) {
  const uploadResult = upload.session?.result ?? null;
  return (
    <>
      {split.target && (
        <Suspense fallback={null}>
          <MaterialSplitDialog
            target={split.target}
            submitting={split.submitting}
            error={split.error}
            onEdit={split.edit}
            onConfirm={() => void split.confirm()}
            onClose={split.close}
          />
        </Suspense>
      )}

      {upload.loading && <UploadProgressPanel progress={upload.progress} />}

      {/* 错误提示 */}
      {upload.error && <Notice tone="error">{upload.error}</Notice>}

      {/* 文件处理失败提示（如 OCR 出错）：必须让律师看到具体原因，而不是只看到"材料缺失" */}
      {uploadResult && uploadResult.warnings.length > 0 && (
        <Notice tone="error">
          <p className="font-semibold">以下文件处理失败，内容可能未读取：</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-6">
            {uploadResult.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </Notice>
      )}

      {/* 同名材料自动编号（#121）：出处和材料面板按新名称区分 */}
      {uploadResult && (uploadResult.renamed?.length ?? 0) > 0 && (
        <Notice>
          <p className="font-semibold">有同名材料，已自动编号区分：</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-6">
            {uploadResult.renamed?.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </Notice>
      )}
    </>
  );
}
