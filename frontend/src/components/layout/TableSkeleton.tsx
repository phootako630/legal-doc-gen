// 表格还没读到时的骨架：外框、表头、行高与 DataTable 的表格一致，换成真表格时周围不跳动
import { Skeleton } from '@/components/ui/skeleton';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { DataTable } from './DataTable';

interface TableSkeletonProps {
  /** 读屏念的，如「正在读取案件列表」 */
  label: string;
  columns: number;
  rows?: number;
  /** 每行有两行字的表格 */
  tall?: boolean;
}

const range = (n: number) => Array.from({ length: n }, (_, i) => i);

export function TableSkeleton({ label, columns, rows = 5, tall }: TableSkeletonProps) {
  return (
    <div role="status" aria-label={label}>
      <div aria-hidden>
        <DataTable className="table-fixed">
          <TableHeader>
            <TableRow>
              {range(columns).map((c) => (
                <TableHead key={c}>
                  <Skeleton className="h-3 w-12 bg-foreground/10" />
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {range(rows).map((r) => (
              <TableRow key={r}>
                {range(columns).map((c) => (
                  <TableCell key={c}>
                    <div className={tall ? 'flex h-12 items-center' : 'flex h-7 items-center'}>
                      <Skeleton className="h-4 w-3/4" />
                    </div>
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </DataTable>
      </div>
    </div>
  );
}
