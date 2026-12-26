// 刷新页面后取回案件时的骨架：左边字段表、右边材料面板，与审核页的分栏一致（材料面板的宽度也按律师
// 上次拖过的算）；窄屏上审核页没有右栏，这里也不显示
import { TableSkeleton } from '@/components/layout/TableSkeleton';
import { Skeleton } from '@/components/ui/skeleton';
import { useLayoutTier, useSidebarWidth } from '@/hooks/useReviewLayout';

export function CaseSkeleton() {
  const tier = useLayoutTier();
  const { rowRef, width } = useSidebarWidth(tier);
  return (
    <div ref={rowRef} className="flex gap-3">
      <div className="min-w-0 flex-1">
        <TableSkeleton label="正在打开案件" columns={4} rows={10} tall />
      </div>
      {tier !== 'drawer' && <Skeleton className="shrink-0" style={{ width }} />}
    </div>
  );
}
