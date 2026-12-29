// 各页表格的统一外观：外框、表头字号与底色、首末列留白、超期标红、操作列都在这里定，各表只管列和内容。审核页字段表排得更密，不用它
import { Table, TableCell, TableHead, TableRow } from '@/components/ui/table';
import { cn } from '@/lib/utils';

interface DataRowProps {
  /** 要标红的 */
  overdue?: boolean;
  /** 点整行就打开；没有内容可打开的行不传。键盘和读屏用行内的「打开」按钮 */
  onOpen?: () => void;
  /** 要从别处跳过来的行，焦点落在这一行上 */
  ref?: React.Ref<HTMLTableRowElement>;
  children: React.ReactNode;
}

/** 点在行内的按钮、菜单上，或刚拖选了文字要复制，都不算点行。「⋯」菜单画在表格外面，但点击事件仍会传到行上 */
function isRowClick(e: React.MouseEvent<HTMLElement>): boolean {
  const target = e.target as Element;
  if (!e.currentTarget.contains(target) || target.closest('button, a')) return false;
  return !window.getSelection()?.toString();
}

/** 一行。底色不透明：横向滚动时，固定在右边的操作列要盖住下面的内容 */
export function DataRow({ overdue, onOpen, ref, children }: DataRowProps) {
  return (
    <TableRow
      ref={ref}
      tabIndex={ref ? -1 : undefined}
      onClick={onOpen && ((e) => isRowClick(e) && onOpen())}
      className={cn(
        // 焦点框画在各个格子上：画在行上会被固定的操作列盖住
        'outline-none focus:*:inset-shadow-[0_2px_var(--color-ring),0_-2px_var(--color-ring)]',
        overdue ? 'bg-status-missing-bg hover:bg-status-missing-bg' : 'bg-card hover:bg-muted',
        onOpen && 'cursor-pointer',
      )}
    >
      {children}
    </TableRow>
  );
}

/** 操作列固定在右边：窄屏要横向滚动时，操作一直看得到 */
export function ActionHead({ className }: { className?: string }) {
  return <TableHead className={cn('sticky right-0 bg-muted text-right', className)}>操作</TableHead>;
}

export function ActionCell({ className, children }: {
  className?: string;
  children: React.ReactNode;
}) {
  return <TableCell className={cn('sticky right-0 bg-inherit', className)}>{children}</TableCell>;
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
