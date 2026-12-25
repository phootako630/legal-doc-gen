// 各页表格的统一外观：外框、表头字号与底色、首末列留白、超期标红、操作列都在这里定，各表只管列和内容。审核页字段表排得更密，不用它
import { Table, TableCell, TableHead, TableRow } from '@/components/ui/table';
import { cn } from '@/lib/utils';

/** 一行；overdue 是要标红的。底色不透明：横向滚动时，固定在右边的操作列要盖住下面的内容 */
export function DataRow({ overdue, children }: { overdue?: boolean; children: React.ReactNode }) {
  return (
    <TableRow className={overdue ? 'bg-red-50 hover:bg-red-50' : 'bg-card hover:bg-muted'}>
      {children}
    </TableRow>
  );
}

/** 操作列固定在右边：窄屏要横向滚动时，操作一直看得到 */
export function ActionHead({ className }: { className?: string }) {
  return <TableHead className={cn('sticky right-0 bg-muted text-right', className)}>操作</TableHead>;
}

export function ActionCell({ children }: { children: React.ReactNode }) {
  return <TableCell className="sticky right-0 bg-inherit">{children}</TableCell>;
}

/** 没有内容的格子 */
export function EmptyCell() {
  return <span className="text-muted-foreground">—</span>;
}

export function DataTable({ className, children }: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card">
      <Table
        className={cn(
          '[&_thead]:bg-muted [&_th]:text-xs [&_th]:font-medium [&_th]:text-muted-foreground',
          '[&_tr>*:first-child]:pl-4 [&_tr>*:last-child]:pr-4',
          className,
        )}
      >
        {children}
      </Table>
    </div>
  );
}
