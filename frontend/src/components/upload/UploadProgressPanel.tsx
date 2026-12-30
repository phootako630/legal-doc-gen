// 上传处理进度：逐份读取时显示不确定态；识别扫描件首页（要看标题才能认出类型的才识别）时显示处理了几份
import { Loader2, ScanText } from 'lucide-react';
import { Progress } from '@/components/ui/progress';
import type { UploadProgress } from '@/lib/types';

export function UploadProgressPanel({ progress }: { progress: UploadProgress | null }) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-muted/30 px-4 py-3">
      <div className="flex items-center gap-2 text-sm">
        {progress?.stage === 'OCR识别中' ? (
          <ScanText className="h-4 w-4 shrink-0 text-primary" />
        ) : (
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-primary" />
        )}
        <span className="font-medium">
          {progress === null
            ? '正在上传文件…'
            : progress.stage === 'OCR识别中'
              ? `正在识别扫描件：${progress.filename ?? ''}`
              : `正在读取：${progress.filename ?? ''}`}
        </span>
        {progress !== null && progress.total_files > 1 && (
          <span className="ml-auto text-xs text-muted-foreground tabular-nums">
            第 {progress.file_index}/{progress.total_files} 个文件
          </span>
        )}
      </div>
      {progress?.stage === 'OCR识别中' && progress.total_pages > 0 ? (
        <>
          <Progress value={Math.round((progress.done_pages / progress.total_pages) * 100)} />
          <p className="text-xs text-muted-foreground tabular-nums">
            已处理 {progress.done_pages}/{progress.total_pages}{' '}
            份（只看扫描件的首页，用来判断材料类型）
          </p>
        </>
      ) : (
        <>
          <Progress value={null} />
          {progress === null && (
            <p className="text-xs text-muted-foreground">
              文件较大时可能需要几分钟，请不要关闭页面
            </p>
          )}
        </>
      )}
    </div>
  );
}
