// 材料面板加载上传材料时的「正在加载」与「加载失败」两种状态（PDF 与 Word 文字共用，#246、#247）。
import { TriangleAlert } from 'lucide-react';
import { Skeleton } from '@/components/ui/skeleton';

/** 形状同打开后的面板：上面一行翻页，下面是材料 */
export function MaterialLoading() {
  return (
    <div role="status" aria-label="正在加载上传材料" className="flex h-full min-h-40 flex-col gap-2">
      <Skeleton className="h-7 w-48" />
      <Skeleton className="min-h-0 flex-1" />
    </div>
  );
}

export function MaterialLoadError({ message }: { message: string }) {
  return (
    <div className="flex h-40 items-center justify-center gap-2 px-4 text-sm text-status-missing">
      <TriangleAlert className="h-4 w-4 shrink-0" />
      {message}
    </div>
  );
}
