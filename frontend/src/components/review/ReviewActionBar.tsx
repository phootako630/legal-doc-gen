// 审核页底部操作栏：新建案件 / 补充材料 / 整体反馈 / 确认并生成起诉状（含生成中与出错提示）
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { ArrowRight, FilePlus2, Loader2, MessageSquareWarning, TriangleAlert } from 'lucide-react';

interface ReviewActionBarProps {
  generating: boolean;
  error: string | null;
  onBack: () => void;
  /** 不能补充的案件不传，不显示按钮 */
  onSupplement?: () => void;
  onFeedback: () => void;
  onGenerate: () => void;
}

export function ReviewActionBar({
  generating,
  error,
  onBack,
  onSupplement,
  onFeedback,
  onGenerate,
}: ReviewActionBarProps) {
  return (
    <Card className="sticky bottom-0 z-10 flex-row items-center justify-between px-4 py-3">
      <div className="flex items-center gap-2">
        <Button variant="outline" onClick={onBack} disabled={generating}>
          <FilePlus2 />
          新建案件
        </Button>
        {onSupplement && (
          <Button variant="outline" onClick={onSupplement} disabled={generating}>补充材料</Button>
        )}
        <Button
          variant="ghost"
          onClick={onFeedback}
          className="text-muted-foreground hover:text-foreground"
        >
          <MessageSquareWarning />
          反馈问题
        </Button>
      </div>

      <div className="flex flex-col items-end gap-1.5">
        {error && (
          <p className="flex items-center gap-1.5 text-xs text-destructive">
            <TriangleAlert className="h-3.5 w-3.5" />
            {error}
          </p>
        )}
        {generating && <p className="text-xs text-muted-foreground">正在按模板生成起诉状…</p>}
        <Button onClick={onGenerate} disabled={generating} className="min-w-44">
          {generating ? (
            <>
              <Loader2 className="animate-spin" />
              生成中…
            </>
          ) : (
            <>
              确认并生成起诉状
              <ArrowRight />
            </>
          )}
        </Button>
      </div>
    </Card>
  );
}
