// 材料面板加载上传材料时的「正在加载」与「加载失败」两种状态（PDF 与 Word 文字共用，#246、#247）。
import { Loader2, TriangleAlert } from 'lucide-react';

export function MaterialLoading() {
  return (
    <div className="flex h-40 items-center justify-center gap-2 text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin" />
      正在加载上传材料…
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
