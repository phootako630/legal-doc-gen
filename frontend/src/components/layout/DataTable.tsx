// 各页表格的统一外观：外框、表头字号与底色、首末列留白都在这里定，各表只管列和内容。审核页字段表排得更密，不用它
import { Table } from '@/components/ui/table';
import { cn } from '@/lib/utils';

export function DataTable({ className, children }: { className?: string; children: React.ReactNode }) {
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
