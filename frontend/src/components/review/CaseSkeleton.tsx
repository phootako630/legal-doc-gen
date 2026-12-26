// 刷新页面后取回案件时的骨架：左边字段表、右边材料面板，与审核页的分栏一致
import { TableSkeleton } from '@/components/layout/TableSkeleton';
import { Skeleton } from '@/components/ui/skeleton';

export function CaseSkeleton() {
  return (
    <div className="flex gap-3">
      <div className="min-w-0 flex-1">
        <TableSkeleton label="正在打开案件" columns={4} rows={10} tall />
      </div>
      <Skeleton className="hidden w-[36%] xl:block" />
    </div>
  );
}
